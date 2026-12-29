from pydantic import BaseModel, Field
from typing import Optional

class AIAnalysisResult(BaseModel):
    is_relevant: bool = Field(description="Is this post actually expressing a problem with Meta/FB/Instagram ads? True ONLY if the post explicitly discusses advertising pain, frustration, or optimization. False for completely unrelated content.")
    is_icp: bool = Field(description="Is the author likely a decision-maker (Founder, CMO, Growth Lead, marketer, agency owner, e-commerce operator) at a brand spending on advertising? Be generous - anyone discussing ad operations could be a prospect.")
    company_fit: str = Field(description="Must be one of: 'HIGH', 'MEDIUM', 'LOW'. HIGH = established brand with clear ad spend. MEDIUM = active advertiser but size unclear. LOW = small/new/unverified.")
    pain_category: str = Field(description="Must be one of: 'ROAS Decline', 'CPA Increase', 'Creative Fatigue', 'Scaling Problems', 'Tracking/Attribution', 'CPM Increase', 'None'")
    pain_evidence: str = Field(description="Quote or explain the explicit evidence from the text that led to the pain category classification.")
    intent_level: str = Field(description="Must be one of: 'HIGH', 'MEDIUM', 'LOW'. HIGH = actively asking for help/solution/recommendation. MEDIUM = sharing metrics/complaining to community. LOW = generic observation with no action signal.")
    spotnxt_fit: str = Field(description="Must be one of: 'HIGH', 'MEDIUM', 'LOW'. HIGH = needs campaign intelligence, creative diagnosis, or optimization. MEDIUM = basic reporting needs. LOW = unrelated to what Spotnxt solves.")
    reasoning: str = Field(description="A 2-3 sentence explanation of why these classifications were chosen. Reference specific text from the post.")
    disqualification_reason: Optional[str] = Field(default=None, description="If the post is clearly irrelevant, explain why. Null if the post is relevant.")
