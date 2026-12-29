from pydantic import BaseModel, Field
from typing import List, Dict, Any, Optional
from enum import Enum

class ComparisonLevel(str, Enum):
    CAMPAIGN = "campaign"
    ADSET = "adset"
    AD = "ad"

class DiffObject(BaseModel):
    field: str
    entity_a_value: Any
    entity_b_value: Any
    variance: Optional[str] = None
    
class MetricComparison(BaseModel):
    metric_name: str
    entity_a_value: float
    entity_b_value: float
    percentage_difference: float
    winner: Optional[str] = None # 'A', 'B', or 'TIE'

class AIRecommendation(BaseModel):
    title: str
    description: str
    expected_impact: str
    action_payload: Dict[str, Any]

class ComparisonRequest(BaseModel):
    level: ComparisonLevel
    ad_account_id: str = Field(..., description="The Meta Ad Account ID (e.g. act_12345)")
    entity_ids: List[str] = Field(..., min_items=2, max_items=2, description="List of 2 entity IDs to compare")

class ComparisonResponse(BaseModel):
    level: ComparisonLevel
    entity_a_id: str
    entity_b_id: str
    configuration_diffs: List[DiffObject]
    metrics_comparison: List[MetricComparison]
    ai_analysis: str
    recommendations: List[AIRecommendation]
