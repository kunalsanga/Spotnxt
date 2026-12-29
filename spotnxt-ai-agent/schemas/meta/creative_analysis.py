from pydantic import BaseModel
from typing import List, Dict


class CreativeAnalysisConfig(BaseModel):
    campaign_ids: List[str]


class CreativeAnalysisRequest(BaseModel):
    ad_account_id: str
    config: CreativeAnalysisConfig
