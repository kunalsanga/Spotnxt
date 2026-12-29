from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List

class TargetAudienceSpec(BaseModel):
    interests: str = Field(..., description="e.g., SaaS, Growth Hacking")
    age: str = Field(..., description="e.g., 25-45")
    gender: str = Field(..., description="e.g., All")
    geography: str = Field(..., description="e.g., US, UK, IN")

class VideoGenerationRequest(BaseModel):
    ad_set_id: str
    product_details: str
    target_audience: TargetAudienceSpec
    hook_direction: str = Field(..., description="e.g., Time-saving, ROI focus, Fear of missing out")

class AsyncJobResponse(BaseModel):
    job_id: str
    status: str = Field(..., description="PENDING, PROCESSING, COMPLETED, FAILED")
    message: str

class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    video_url: Optional[str] = None
    error_details: Optional[str] = None
    progress_percentage: int = 0

# --- Script Generation Specific Schemas ---

class AdCopyInput(BaseModel):
    primary_text: str = Field(..., description="Main ad copy text")
    headline: str = Field(..., description="Ad headline")
    description: str = Field(default="", description="Ad description")

class AdCreativeInput(BaseModel):
    call_to_action: str = Field(default="LEARN_MORE", description="CTA type e.g., LEARN_MORE, SIGN_UP")
    destination_url: str = Field(default="", description="Landing page URL")

class VideoScriptRequest(BaseModel):
    """Accepts the ad data from the AI campaign generator directly."""
    ad_name: str = Field(..., description="Name of the ad")
    ad_type: str = Field(default="VIDEO", description="Ad type, should be VIDEO")
    copy_angle: str = Field(default="", description="e.g., Social Proof, Urgency, FOMO")
    hook: str = Field(..., description="The hook line for the ad")
    ad_copy: AdCopyInput
    creative: AdCreativeInput = AdCreativeInput()
    image_prompt: str = Field(default="", description="Visual description / scene prompt from campaign generator")
    pain_point: str = Field(default="", description="Target audience pain point")
    ad_reasoning: str = Field(default="", description="Why this ad type was chosen")
    # Optional: target audience context (from ad set level, not always in the ad JSON)
    target_audience: Optional[TargetAudienceSpec] = None
    # v2: Optional creative script (screenplay, dialogue, reel script, etc.)
    creative_script: Optional[str] = Field(default=None, description="Optional screenplay, dialogue, or narrative script. When provided, the storyboard will faithfully preserve its structure.")

class VideoScriptResponse(BaseModel):
    ad_set_id: str
    visual_dna: Dict[str, Any] = Field(description="Actor/avatar description")
    environment: Dict[str, Any] = Field(description="Set/lighting details")
    audio_script: Dict[str, str] = Field(description="Decoupled TTS script keys: hook, problem, solution, offer, cta")
    edit_timeline: List[Dict[str, Any]] = Field(description="Shot-by-shot breakdown")
    detailed_summary: str = Field(description="A detailed description of what the video will look like and the story it tells.")
    # v2 expansions (Optional — backward compatible)
    story_dna: Optional[Dict[str, Any]] = Field(default=None, description="Narrative metadata: genre, tone, emotional arc")
    camera_dna: Optional[Dict[str, Any]] = Field(default=None, description="Default camera style for the entire ad")
    characters: Optional[List[Dict[str, Any]]] = Field(default=None, description="All characters appearing in the ad")
    prop_dna: Optional[Dict[str, Any]] = Field(default=None, description="Props that must persist visually across scenes")