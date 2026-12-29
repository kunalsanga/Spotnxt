from pydantic import BaseModel, Field
from typing import List, Dict, Optional

class VisualDNALock(BaseModel):
    reference_image_path: Optional[str] = Field(default=None, description="Local path or URL to the fixed avatar reference image")    
    face_id: str = Field(description="e.g., sharp jawline, almond brown eyes, symmetrical face")
    hair_signature: str = Field(description="e.g., short textured side-part dark brown hair")
    wardrobe_lock: str = Field(description="e.g., matte black blazer + charcoal crewneck only")
    body_language_signature: str = Field(description="e.g., controlled minimal confident movements")

class EnvironmentLock(BaseModel):
    set_name: str = Field(description="e.g., Spotnxt Command Room Alpha")
    fixed_elements: List[str] = Field(description="Specific items that MUST appear in the background")
    lighting_atmosphere: str = Field(description="Overall lighting vibe, e.g., cinematic cool tones, neon accents")

class CameraLanguage(BaseModel):
    lens: str = Field(description="e.g., 50mm anamorphic, 24mm wide angle")
    framing: str = Field(description="e.g., Extreme Close-up, Medium Shot, Over-the-shoulder")
    movement: str = Field(description="e.g., static, slow dolly push-in, fast pan left")
    stabilization: str = Field(description="e.g., tripod locked, handheld micro-shake, gimbal smooth")

class ContinuityAnchor(BaseModel):
    anchor_start: str = Field(description="Exact physical state at the start of the shot (e.g., hand lowering from temple)")
    anchor_end: str = Field(description="Exact physical state at the end of the shot (e.g., typing on tablet)")

class ShotConfig(BaseModel):
    shot_id: str = Field(description="e.g., 1A, 1B, 2A")
    clip_type: str = Field(description="'Hero' (features avatar) or 'B-Roll' (product/environment insert)")
    duration_seconds: float = Field(description="Usable edit duration (e.g., 1.5). System will generate handles (+0.5s) automatically.")
    visual_action: str = Field(description="Strictly ONE action per prompt")
    camera: CameraLanguage
    continuity: ContinuityAnchor
    transition_in: str = Field(description="e.g., hard cut, match cut on action, luma fade")
    transition_out: str = Field(description="e.g., wipe right, hard cut")
    associated_audio: str = Field(description="Reference to the decoupled voiceover line played during this shot")

class VideoAdPayload(BaseModel):
    """The strict JSON payload for the V2 Shot-Based Director Engine"""
    ad_set_id: str
    visual_dna: VisualDNALock
    environment: EnvironmentLock
    audio_script: Dict[str, str] = Field(description="Decoupled TTS script keys: hook, problem, solution, offer, cta")
    edit_timeline: List[ShotConfig]
    detailed_summary: str = Field(description="A human-readable, detailed summary of the visual experience, storytelling, and overall vibe of the video ad.")