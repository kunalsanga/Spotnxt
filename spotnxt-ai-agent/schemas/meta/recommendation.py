import uuid
from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List, Literal

# ==============================================================================
# API RESPONSE MODELS: Schemas for data sent FROM the API TO the user.
# ==============================================================================

class RecommendationOut(BaseModel):
    """
    Schema for returning a single recommendation to the frontend.
    This model contains all the information the UI needs to render a rich,
    interactive recommendation card.
    """
    id: uuid.UUID
    category: str = Field(..., description="A high-level category for UI grouping, e.g., 'Budget', 'Audience', 'Creative'.")
    type: str = Field(..., description="The specific type of action, e.g., 'BUDGET_INCREASE', 'INTEREST_TARGETING_ADDITION'.")
    status: str = Field(..., description="The current status of the recommendation, e.g., 'PENDING_APPROVAL', 'APPROVED', 'EXECUTED'.")
    target_entity: Dict[str, Any] = Field(..., description="The ad object this recommendation applies to, e.g., {'campaign_id': '123'}.")
    payload: Dict[str, Any] = Field(..., description="The specific changes proposed by the agent.")
    reasoning: str = Field(..., description="The agent's explanation for why this recommendation is being made.")
    impact: str = Field(..., description="The expected outcome or impact of applying this recommendation.")
    is_editable: bool = Field(..., description="A flag to tell the UI if the 'payload' is modifiable by the user.")

    class Config:
        """Pydantic configuration."""
        from_attributes = True


# ==============================================================================
# API REQUEST MODELS: Schemas for data sent FROM the user TO the API.
# ==============================================================================

class UserDecisionItem(BaseModel):
    """
    Represents a single, explicit user decision on a recommendation.
    The frontend should send one of these for every recommendation that was displayed.
    """
    id: uuid.UUID = Field(..., description="The ID of the recommendation being reviewed.")
    decision: Literal["APPROVED", "REJECTED"] = Field(..., description="The user's explicit decision for this item.")
    modifications: Optional[Dict[str, Any]] = Field(
        None, 
        description="User-defined overrides for the recommendation's payload. Only applicable if the decision is 'APPROVED'."
    )

class RecalculationRequest(BaseModel):
    """
    Defines the parameters for a request to re-run the entire analysis with new constraints.
    """
    new_config: Dict[str, Any] = Field(
        ..., 
        description="The new configuration to apply, e.g., {'total_budget': 20000, 'duration_days': 15}."
    )

class SubmitReviewPayload(BaseModel):
    """
    A unified payload for submitting a user's complete review from the UI.
    This single object can trigger either an execution of approved items or a
    full recalculation of the plan.
    """
    decisions: List[UserDecisionItem] = Field(
        ..., 
        description="A list containing the user's decision for every recommendation."
    )
    recalculation_request: Optional[RecalculationRequest] = Field(
        None,
        description="If provided, the agent will trigger a new analysis task instead of executing the approvals."
    )