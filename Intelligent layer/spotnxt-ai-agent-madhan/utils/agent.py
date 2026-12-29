import asyncio
from typing import Dict, Any, Callable
import logging
import json
import time
import functools
import inspect

# This dictionary acts as a central, in-memory "message bus" or "post office"
# for log queues. Each agent task gets its own queue, identified by its task_id.
LOG_QUEUES: Dict[str, asyncio.Queue] = {}

class InMemoryLogCallbackHandler:
    """
    A handler that pushes log messages to a specific task's asyncio queue.
    This is how the running agent communicates its progress.
    """
    def __init__(self, task_id: str, log_queue: asyncio.Queue):
        self.task_id = task_id
        self.log_queue = log_queue

    async def log(self, message: str):
        """Asynchronously adds a log message to the task's queue."""
        # The API endpoint will read from this same queue to stream logs to the user.
        await self.log_queue.put(message)

def get_log_queue(task_id: str) -> asyncio.Queue:
    """
    Retrieves the log queue for a given task ID. If it doesn't exist,
    it creates and stores a new one. This ensures that both the agent service
    and the API endpoint are using the exact same queue instance.
    """
    if task_id not in LOG_QUEUES:
        LOG_QUEUES[task_id] = asyncio.Queue()
    return LOG_QUEUES[task_id]

def cleanup_log_queue(task_id: str):
    """
    Removes the log queue from the global dictionary once a task is complete.
    This prevents memory leaks by ensuring old queues are garbage collected.
    """
    if task_id in LOG_QUEUES:
        del LOG_QUEUES[task_id]


# -----------------------------------------------------------------
# --- @log_node_io DECORATOR (FIXED) ---
# -----------------------------------------------------------------

# Get a logger for this file
logger = logging.getLogger(__name__)

def log_node_io(node_func: Callable) -> Callable:
    """
    Decorator to log the inputs and outputs of a LangGraph node
    to the backend server logs for debugging and optimization.
    Handles both sync and async functions.
    """
    node_name = node_func.__name__
    
    @functools.wraps(node_func)
    async def async_wrapper(state: Any, *args, **kwargs) -> Any: # Use Any for state
        """Async wrapper for logging node I/O."""
        logger.info(f"--- 🚀 NODE START: {node_name} ---")
        
        # --- THIS IS THE FIX ---
        # Use hasattr() and attribute access (state.meta_ads_data)
        # instead of dictionary access (state.get("meta_ads_data"))
        try:
            if hasattr(state, "meta_ads_data") and state.meta_ads_data:
                input_count = len(state.meta_ads_data)
                logger.info(f"{node_name} (Input): Reading {input_count} campaigns from state.")
            else:
                # For synthesizer nodes, log the keys they read
                state_keys = [attr for attr in dir(state) if not attr.startswith('__') and not callable(getattr(state, attr))]
                relevant_keys = [k for k in state_keys if 'analysis' in k or 'score' in k or 'results' in k]
                logger.info(f"{node_name} (Input): Reading state keys: {relevant_keys}")
        except Exception as e:
            logger.warning(f"{node_name} (Input): Could not log input summary: {e}")
        # --- END OF FIX ---

        start_time = time.monotonic()
        try:
            # Await the async node function
            output_dict = await node_func(state, *args, **kwargs)
            
            end_time = time.monotonic()
            duration = end_time - start_time
            
            # Log Output
            try:
                output_json = json.dumps(output_dict, default=str)
                logger.info(f"{node_name} (Output): {output_json}")
            except Exception as json_e:
                logger.error(f"{node_name} (Output): Failed to serialize output: {json_e}")
                
            logger.info(f"--- ✅ NODE END: {node_name} (Duration: {duration:.2f}s) ---")
            return output_dict
            
        except Exception as e:
            end_time = time.monotonic()
            duration = end_time - start_time
            logger.exception(f"--- ❌ NODE ERROR: {node_name} (Duration: {duration:.2f}s) ---")
            raise e

    @functools.wraps(node_func)
    def sync_wrapper(state: Any, *args, **kwargs) -> Any: # Use Any for state
        """Sync wrapper for logging node I/O."""
        logger.info(f"--- 🚀 NODE START: {node_name} ---")
        
        # --- THIS IS THE FIX ---
        try:
            if hasattr(state, "meta_ads_data") and state.meta_ads_data:
                input_count = len(state.meta_ads_data)
                logger.info(f"{node_name} (Input): Reading {input_count} campaigns from state.")
            else:
                state_keys = [attr for attr in dir(state) if not attr.startswith('__') and not callable(getattr(state, attr))]
                relevant_keys = [k for k in state_keys if 'analysis' in k or 'score' in k or 'results' in k]
                logger.info(f"{node_name} (Input): Reading state keys: {relevant_keys}")
        except Exception as e:
            logger.warning(f"{node_name} (Input): Could not log input summary: {e}")
        # --- END OF FIX ---
            
        start_time = time.monotonic()
        try:
            output_dict = node_func(state, *args, **kwargs)
            end_time = time.monotonic()
            duration = end_time - start_time
            logger.info(f"{node_name} (Output): {json.dumps(output_dict, default=str)}")
            logger.info(f"--- ✅ NODE END: {node_name} (Duration: {duration:.2f}s) ---")
            return output_dict
            
        except Exception as e:
            end_time = time.monotonic()
            duration = end_time - start_time
            logger.exception(f"--- ❌ NODE ERROR: {node_name} (Duration: {duration:.2f}s) ---")
            raise e

    # Return the correct wrapper based on the node function type
    if inspect.iscoroutinefunction(node_func):
        return async_wrapper
    else:
        return sync_wrapper