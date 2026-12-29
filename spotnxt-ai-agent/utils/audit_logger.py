# utils/audit_logger.py
"""
Comprehensive Audit Flow Logger

Provides human-readable, structured logging for the audit workflow.
Shows complete data flow through all audit nodes with clear formatting.
"""

import logging
import time
import json
from typing import Any, Dict, List, Optional
from datetime import datetime
from functools import wraps

# Configure the audit_flow logger to actually display messages
logger = logging.getLogger("audit_flow")
logger.setLevel(logging.INFO)

# Add console handler if not already present
if not logger.handlers:
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    # Simple format that just shows the message (we format it ourselves)
    console_handler.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(console_handler)

# ============================================================================
# FORMATTING CONSTANTS
# ============================================================================

BANNER_WIDTH = 80
BOX_CHAR = "═"
LINE_CHAR = "─"
CORNER_TL = "╔"
CORNER_TR = "╗"
CORNER_BL = "╚"
CORNER_BR = "╝"
BOX_LEFT = "║"
STEP_CORNER_TL = "┌"
STEP_CORNER_TR = "┐"
STEP_CORNER_BL = "└"
STEP_CORNER_BR = "┘"
STEP_DIVIDER = "├"

# ============================================================================
# AUDIT FLOW LOGGER CLASS
# ============================================================================

class AuditFlowLogger:
    """
    A comprehensive logger for tracking audit workflow execution.
    
    Provides human-readable logs showing:
    - Which file/node is being called
    - What data goes into each node
    - What processing happens
    - What data comes out
    - Timing information for each step
    - Complete flow summary
    """
    
    # Static step ordering for consistent numbering
    NODE_ORDER = [
        "fetch_data",
        "analyze_metrics", 
        "analyze_trends",
        "classify_objective",
        "fetch_creatives",
        "audit_creatives",
        "fetch_pixel_data",
        "run_diagnostics",
        "consult_memory",
        "compile_report"
    ]
    
    def __init__(self, ad_account_id: str = None, user_id: str = None, mode: str = "normal_audit", model: str = None):
        self.ad_account_id = ad_account_id
        self.user_id = user_id
        self.mode = mode
        self.model = model
        self.current_step = 0
        self.total_steps = len(self.NODE_ORDER)
        self.start_time = None
        self.step_timings = []
        self.execution_log = []
        
    def _format_banner(self, text: str, char: str = BOX_CHAR) -> str:
        """Create a banner with centered text."""
        padding = (BANNER_WIDTH - len(text) - 4) // 2
        line = char * BANNER_WIDTH
        padded_text = f"{BOX_LEFT} {' ' * padding}{text}{' ' * padding} {BOX_LEFT}"
        # Adjust for odd lengths
        if len(padded_text) < BANNER_WIDTH:
            padded_text = padded_text[:-2] + "  " + BOX_LEFT
        return f"{CORNER_TL}{line[2:-2]}{CORNER_TR}\n{padded_text}\n{CORNER_BL}{line[2:-2]}{CORNER_BR}"
    
    def _format_step_header(self, step_num: int, total: int, node_name: str, file_name: str) -> str:
        """Create a step header box."""
        title = f" STEP {step_num}/{total}: {node_name.upper().replace('_', ' ')} ({file_name}) "
        line = LINE_CHAR * (BANNER_WIDTH - 2)
        return f"{STEP_CORNER_TL}{line}{STEP_CORNER_TR}\n│{title.ljust(BANNER_WIDTH - 2)}│\n{STEP_DIVIDER}{line}┤"
    
    def _format_data_section(self, icon: str, label: str, items: List[str]) -> str:
        """Format a data section with icon and bullet points."""
        lines = [f"│ {icon} {label}:".ljust(BANNER_WIDTH - 1) + "│"]
        for item in items:
            lines.append(f"│   • {item}".ljust(BANNER_WIDTH - 1) + "│")
        return "\n".join(lines)
    
    def _format_step_footer(self, duration: float) -> str:
        """Create a step footer with duration."""
        duration_text = f"⏱️  Duration: {duration:.2f}s"
        line = LINE_CHAR * (BANNER_WIDTH - 2)
        return f"│{' ' * (BANNER_WIDTH - 2)}│\n│ {duration_text}".ljust(BANNER_WIDTH) + f"│\n{STEP_CORNER_BL}{line}{STEP_CORNER_BR}"
    
    def _truncate_value(self, value: Any, max_length: int = 50) -> str:
        """Safely truncate a value for display."""
        str_val = str(value)
        if len(str_val) > max_length:
            return str_val[:max_length] + "..."
        return str_val
    
    def _format_dict_summary(self, data: Dict, max_items: int = 5) -> List[str]:
        """Convert a dictionary to a list of summary strings."""
        items = []
        for i, (key, value) in enumerate(data.items()):
            if i >= max_items:
                items.append(f"... and {len(data) - max_items} more items")
                break
            items.append(f"{key}: {self._truncate_value(value)}")
        return items
    
    def _format_list_summary(self, data: List, item_label: str = "item", max_items: int = 3) -> List[str]:
        """Convert a list to a summary."""
        items = [f"Count: {len(data)} {item_label}(s)"]
        for i, item in enumerate(data[:max_items]):
            if isinstance(item, dict):
                name = item.get("name") or item.get("campaign_name") or item.get("ad_name") or f"{item_label} {i+1}"
                items.append(f"{i+1}. {self._truncate_value(name)}")
            else:
                items.append(f"{i+1}. {self._truncate_value(item)}")
        if len(data) > max_items:
            items.append(f"... and {len(data) - max_items} more")
        return items

    # =========================================================================
    # PUBLIC API
    # =========================================================================
    
    def start_audit(self):
        """Log the start of an audit workflow."""
        self.start_time = time.time()
        self.current_step = 0
        
        mode_display = self.mode.replace("_", " ").title() if self.mode else "Normal Audit"
        
        banner_lines = [
            "",
            "=" * BANNER_WIDTH,
            f"{'AUDIT WORKFLOW STARTED':^{BANNER_WIDTH}}",
            f"{'Ad Account: ' + str(self.ad_account_id) + ' | User: ' + str(self.user_id) + ' | Mode: ' + mode_display + ' | Model: ' + str(self.model):^{BANNER_WIDTH}}",
            f"{'Started at: ' + datetime.now().strftime('%Y-%m-%d %H:%M:%S'):^{BANNER_WIDTH}}",
            "=" * BANNER_WIDTH,
            ""
        ]
        
        log_text = "\n".join(banner_lines)
        logger.info(log_text)
        self.execution_log.append({"event": "audit_start", "timestamp": datetime.now().isoformat()})
        
    def log_node_start(self, node_name: str, file_name: str, input_data: Dict[str, Any] = None):
        """
        Log the start of a node execution.
        
        Args:
            node_name: The name of the node being executed
            file_name: The source file name
            input_data: Dictionary of input data to log
        """
        self.current_step += 1
        step_start_time = time.time()
        
        # Store for timing
        self.step_timings.append({
            "node": node_name,
            "file": file_name,
            "start_time": step_start_time
        })
        
        # Format header
        header = f"\n{'─' * BANNER_WIDTH}"
        step_title = f"STEP {self.current_step}/{self.total_steps}: {node_name.upper().replace('_', ' ')}"
        file_info = f"📁 File: {file_name}"
        
        lines = [
            header,
            f"┌{'─' * (BANNER_WIDTH - 2)}┐",
            f"│ {step_title.ljust(BANNER_WIDTH - 4)} │",
            f"│ {file_info.ljust(BANNER_WIDTH - 4)} │",
            f"├{'─' * (BANNER_WIDTH - 2)}┤",
        ]
        
        # Format input data
        if input_data:
            lines.append(f"│ 📥 INPUT:".ljust(BANNER_WIDTH - 1) + "│")
            for key, value in input_data.items():
                if isinstance(value, list):
                    summary = f"{key}: {len(value)} items"
                elif isinstance(value, dict):
                    summary = f"{key}: {len(value)} keys"
                else:
                    summary = f"{key}: {self._truncate_value(value, 40)}"
                lines.append(f"│   • {summary}".ljust(BANNER_WIDTH - 1) + "│")
        
        lines.append(f"│{'':^{BANNER_WIDTH - 2}}│")
        lines.append(f"│ ⚙️  PROCESSING...".ljust(BANNER_WIDTH - 1) + "│")
        
        log_text = "\n".join(lines)
        logger.info(log_text)
        
        self.execution_log.append({
            "event": "node_start",
            "node": node_name,
            "file": file_name,
            "step": self.current_step,
            "input_summary": {k: type(v).__name__ for k, v in (input_data or {}).items()}
        })
    
    def log_processing_step(self, message: str):
        """Log an intermediate processing step."""
        formatted = f"│   → {message}".ljust(BANNER_WIDTH - 1) + "│"
        logger.info(formatted)
    
    def log_decision(self, decision_point: str, result: str):
        """Log a decision/branching point."""
        formatted = f"│   🔀 {decision_point}: {result}".ljust(BANNER_WIDTH - 1) + "│"
        logger.info(formatted)
        
    def log_node_complete(self, node_name: str, output_data: Dict[str, Any] = None, success: bool = True):
        """
        Log the completion of a node execution.
        
        Args:
            node_name: The name of the node that completed
            output_data: Dictionary of output data to log
            success: Whether the node completed successfully
        """
        # Calculate duration
        duration = 0
        if self.step_timings:
            last_step = self.step_timings[-1]
            if last_step["node"] == node_name:
                duration = time.time() - last_step["start_time"]
                last_step["duration"] = duration
        
        status_icon = "✅" if success else "❌"
        status_text = "COMPLETED" if success else "FAILED"
        
        lines = [f"│{'':^{BANNER_WIDTH - 2}}│"]
        
        # Format output data
        if output_data:
            lines.append(f"│ 📤 OUTPUT:".ljust(BANNER_WIDTH - 1) + "│")
            for key, value in output_data.items():
                if isinstance(value, list):
                    lines.append(f"│   • {key}: {len(value)} items".ljust(BANNER_WIDTH - 1) + "│")
                    # Show first few items if they have names
                    for i, item in enumerate(value[:3]):
                        if isinstance(item, dict):
                            name = item.get("name") or item.get("campaign_name") or item.get("metric") or f"Item {i+1}"
                            lines.append(f"│     {i+1}. {self._truncate_value(name, 50)}".ljust(BANNER_WIDTH - 1) + "│")
                    if len(value) > 3:
                        lines.append(f"│     ... and {len(value) - 3} more".ljust(BANNER_WIDTH - 1) + "│")
                elif isinstance(value, dict):
                    lines.append(f"│   • {key}:".ljust(BANNER_WIDTH - 1) + "│")
                    for k, v in list(value.items())[:3]:
                        lines.append(f"│     - {k}: {self._truncate_value(v, 40)}".ljust(BANNER_WIDTH - 1) + "│")
                else:
                    lines.append(f"│   • {key}: {self._truncate_value(value, 50)}".ljust(BANNER_WIDTH - 1) + "│")
        
        lines.append(f"│{'':^{BANNER_WIDTH - 2}}│")
        lines.append(f"│ {status_icon} {status_text} | ⏱️  Duration: {duration:.2f}s".ljust(BANNER_WIDTH - 1) + "│")
        lines.append(f"└{'─' * (BANNER_WIDTH - 2)}┘")
        
        log_text = "\n".join(lines)
        logger.info(log_text)
        
        self.execution_log.append({
            "event": "node_complete",
            "node": node_name,
            "step": self.current_step,
            "duration": duration,
            "success": success,
            "output_keys": list((output_data or {}).keys())
        })
    
    def log_error(self, node_name: str, error: str):
        """Log an error that occurred during node execution."""
        lines = [
            f"│{'':^{BANNER_WIDTH - 2}}│",
            f"│ ❌ ERROR in {node_name}:".ljust(BANNER_WIDTH - 1) + "│",
            f"│   {self._truncate_value(error, 60)}".ljust(BANNER_WIDTH - 1) + "│",
            f"└{'─' * (BANNER_WIDTH - 2)}┘"
        ]
        logger.error("\n".join(lines))
        
        self.execution_log.append({
            "event": "error",
            "node": node_name,
            "error": str(error)[:200]
        })
    
    def log_status_checkpoint(self, title: str, success: bool, message: str = None):
        """
        Log a stylized status checkpoint box within an audit flow.
        
        Args:
            title: The title of the checkpoint (e.g., "Demographic Details")
            success: Whether the operation was successful
            message: Optional detail message or reason for failure
        """
        status_icon = "✅" if success else "❌"
        status_text = "SUCCESS" if success else "FAILED"
        
        # Consistent with BANNER_WIDTH from class
        lines = [
            f"┌{'─' * (BANNER_WIDTH - 2)}┐",
            f"│ {title.upper().center(BANNER_WIDTH - 4)} │",
            f"├{'─' * (BANNER_WIDTH - 2)}┤",
            f"│{'':^{BANNER_WIDTH - 2}}│",
            f"│ {status_icon} {status_text}: {message if message else ''}".ljust(BANNER_WIDTH - 1) + "│",
            f"└{'─' * (BANNER_WIDTH - 2)}┘"
        ]
        logger.info("\n".join(lines))
        
        self.execution_log.append({
            "event": "checkpoint",
            "title": title,
            "success": success,
            "message": message
        })
    
    def complete_audit(self, final_results: Dict[str, Any] = None):
        """Log the completion of the entire audit workflow."""
        total_duration = time.time() - self.start_time if self.start_time else 0
        
        # Extract summary stats
        issues_count = 0
        health_score = "N/A"
        
        if final_results:
            report = final_results.get("ai_generated_report", {})
            issues = report.get("issues", [])
            issues_count = len(issues)
            summary = report.get("summary", {})
            health_score = summary.get("health_score", "N/A")
        
        banner_lines = [
            "",
            "=" * BANNER_WIDTH,
            f"{'AUDIT WORKFLOW COMPLETED':^{BANNER_WIDTH}}",
            f"{'Total Duration: ' + f'{total_duration:.2f}s' + ' | Issues Found: ' + str(issues_count) + ' | Health Score: ' + str(health_score):^{BANNER_WIDTH}}",
            "=" * BANNER_WIDTH,
            "",
            "STEP SUMMARY:",
        ]
        
        for timing in self.step_timings:
            node = timing.get("node", "Unknown")
            duration = timing.get("duration", 0)
            banner_lines.append(f"  • {node}: {duration:.2f}s")
        
        banner_lines.append("")
        
        log_text = "\n".join(banner_lines)
        logger.info(log_text)
        
        self.execution_log.append({
            "event": "audit_complete",
            "total_duration": total_duration,
            "issues_count": issues_count,
            "health_score": health_score
        })
    
    def get_execution_summary(self) -> List[Dict]:
        """Get the full execution log for analysis."""
        return self.execution_log


# ============================================================================
# GLOBAL INSTANCE MANAGEMENT
# ============================================================================

_current_audit_logger: Optional[AuditFlowLogger] = None

def get_audit_logger() -> Optional[AuditFlowLogger]:
    """Get the current audit logger instance."""
    global _current_audit_logger
    return _current_audit_logger

def create_audit_logger(ad_account_id: str = None, user_id: str = None, mode: str = "normal_audit", model: str = None) -> AuditFlowLogger:
    """Create a new audit logger instance and set it as current."""
    global _current_audit_logger
    _current_audit_logger = AuditFlowLogger(ad_account_id, user_id, mode, model)
    return _current_audit_logger

def clear_audit_logger():
    """Clear the current audit logger."""
    global _current_audit_logger
    _current_audit_logger = None


# ============================================================================
# DECORATOR FOR EASY NODE LOGGING
# ============================================================================

def audit_logged(node_name: str, file_name: str):
    """
    Decorator to automatically add audit logging to a node function.
    
    Usage:
        @audit_logged("fetch_data", "meta_ads_audit.py")
        async def meta_ads_audit_node(state, config):
            ...
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(state, *args, **kwargs):
            audit_logger = get_audit_logger()
            
            if audit_logger:
                # Log node start with relevant input
                input_summary = {}
                if hasattr(state, 'get'):
                    input_summary = {
                        "ad_account_id": state.get("ad_account_id"),
                        "user_id": state.get("user_id"),
                        "mode": state.get("mode"),
                    }
                audit_logger.log_node_start(node_name, file_name, input_summary)
            
            try:
                result = await func(state, *args, **kwargs)
                
                if audit_logger:
                    output_summary = {}
                    if isinstance(result, dict):
                        output_summary = {k: v for k, v in result.items() if v is not None}
                    audit_logger.log_node_complete(node_name, output_summary, success=True)
                
                return result
                
            except Exception as e:
                if audit_logger:
                    audit_logger.log_error(node_name, str(e))
                    audit_logger.log_node_complete(node_name, success=False)
                raise
        
        return wrapper
    return decorator
