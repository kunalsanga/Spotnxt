from pydantic import BaseModel, Field, model_validator
from typing import Optional, Any, Dict
from datetime import datetime
from uuid import UUID
# Import your existing report schema
from schemas.meta.audit_report import AiAuditReport 

class DashboardTaskItem(BaseModel):
    """
    A lightweight summary of an agent task for the dashboard activity list.
    """
    id: UUID
    created_at: datetime
    status: str
    task_type: str
    ad_account_id: Optional[str] = None
    summary_title: str = Field(..., description="A human-readable title for the task.")

    class Config:
        from_attributes = True # Pydantic v2 alias for orm_mode

    @model_validator(mode='before')
    @classmethod
    def generate_summary_title(cls, data: Any) -> Any:
        """
        Dynamically creates a title from the task data.
        'data' here is the AgentTask ORM model.
        """
        title = "Agent Task"
        
        # Check if it's the ORM model (has attributes) vs. a dict
        if hasattr(data, 'task_type'):
            task_type = getattr(data, 'task_type', 'Task')
            ad_account_id = getattr(data, 'ad_account_id', None)
            final_report = getattr(data, 'final_report', None)
            status = getattr(data, 'status', 'UNKNOWN')
            
            acc_id_str = f"({ad_account_id})" if ad_account_id else ""

            if task_type == 'ANALYSIS':
                title = f"Ad Account Audit {acc_id_str}"
                
                if status == 'COMPLETED' and final_report and \
                   isinstance(final_report, dict) and 'summary' in final_report and \
                   isinstance(final_report['summary'], dict) and 'ai_verdict' in final_report['summary']:
                    
                    title = final_report['summary']['ai_verdict']
                
                elif status == 'PENDING' or status == 'RUNNING':
                    title = f"Analyzing Ad Account {acc_id_str}..."
                elif status == 'FAILED':
                     title = f"Audit Failed {acc_id_str}"
                elif status == 'AWAITING_CLARIFICATION':
                    title = f"Action Required: Audit {acc_id_str} needs clarification"

            elif task_type == 'BUDGET_OPTIMIZATION':
                title = f"Budget Optimization {acc_id_str}"
                if status == 'PENDING' or status == 'RUNNING':
                    title = f"Optimizing Budget {acc_id_str}..."
                elif status == 'AWAITING_APPROVAL':
                     title = f"Review Budget Recommendations {acc_id_str}"

            elif task_type == 'CREATE_CAMPAIGN':
                title = "New Campaign Creation"
                if status == 'PENDING' or status == 'RUNNING':
                    title = "Creating New Campaign..."

            # This is a bit of a hack to inject the field before validation
            # but is the recommended pattern for derived fields from ORM models.
            if isinstance(data, object) and not isinstance(data, dict):
                 setattr(data, 'summary_title', title)
            elif isinstance(data, dict):
                data['summary_title'] = title

        return data
    
    # This is a helper to call the validator logic when using .from_orm()
    @classmethod
    def from_orm_with_summary(cls, orm_obj: Any) -> 'DashboardTaskItem':
        # This triggers the @model_validator
        return cls.model_validate(orm_obj)


class DashboardTaskDetail(BaseModel):
    """
    The full detail of an agent task, including the complete report.
    """
    id: UUID
    created_at: datetime
    status: str
    previous_status: Optional[str] = None
    task_type: str
    ad_account_id: Optional[str] = None
    initial_requirement: Optional[Dict[str, Any]] = None
    
    # This is the magic: It parses the JSON from the DB
    # back into your Pydantic model for a clean API response.
    # It will be None if the report isn't an AiAuditReport (e.g., error JSON)
    final_report: Optional[AiAuditReport] = None 
    
    # This field will catch any report that doesn't match the schema
    # (e.g., {"error": "..."} or {"clarification_question": "..."})
    raw_final_report: Optional[Dict[str, Any]] = Field(None, alias="final_report")

    approved_actions: Optional[Any] = None 
    user_clarification: Optional[str] = None
    
    class Config:
        from_attributes = True # Pydantic v2 alias for orm_mode
        
    @model_validator(mode='before')
    @classmethod
    def reconcile_reports(cls, data: Any) -> Any:
        """
        This validator attempts to parse final_report into AiAuditReport.
        If it fails, it leaves `final_report` as None and lets
        `raw_final_report` catch the raw dictionary.
        """
        if hasattr(data, 'final_report'):
            final_report_data = getattr(data, 'final_report')
            if isinstance(final_report_data, dict):
                try:
                    # Try to parse as the structured report
                    AiAuditReport.model_validate(final_report_data)
                    # If successful, Pydantic will map it to `final_report`
                except Exception:
                    # If parsing fails, Pydantic will map it to `raw_final_report`
                    # and `final_report` will remain None (its default)
                    pass
        return data