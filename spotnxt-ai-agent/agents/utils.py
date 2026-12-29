from langchain_core.runnables import RunnableConfig
from utils.status_logger import AgentStatusLogger
from utils.agent import get_log_queue, InMemoryLogCallbackHandler
from utils.currency import get_currency_symbol, CURRENCY_SYMBOLS

def get_task_logger(config: RunnableConfig):
    """
    Always return a SAFE logger.
    Never return a logger without a handler.
    """
    configurable = config.get("configurable", {})

    # LangGraph MemorySaver uses thread_id
    task_id = configurable.get("thread_id") or configurable.get("task_id")

    if not task_id:
        # ✅ SAFE NO-OP HANDLER (prevents crashes)
        handler = InMemoryLogCallbackHandler(
            task_id="debug",
            log_queue=[]
        )
        return AgentStatusLogger(callback_handler=handler)

    return AgentStatusLogger(
        callback_handler=InMemoryLogCallbackHandler(
            task_id=str(task_id),
            log_queue=get_log_queue(str(task_id))
        )
    )


# --- Currency Utilities Moved to utils/currency.py ---
