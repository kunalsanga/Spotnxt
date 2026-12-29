from pydantic import BaseModel, Field
from typing import List, Dict, Optional


# ---------------------------------------------------------------------------
# Visual DNA — describes a single character's appearance
# ---------------------------------------------------------------------------
class VisualDNALock(BaseModel):
    reference_image_path: Optional[str] = Field(default=None, description="Local path or URL to the fixed avatar reference image")
    face_id: str = Field(description="e.g., sharp jawline, almond brown eyes, symmetrical face")
    hair_signature: str = Field(description="e.g., short textured side-part dark brown hair")
    wardrobe_lock: str = Field(description="e.g., matte black blazer + charcoal crewneck only")
    body_language_signature: str = Field(description="e.g., controlled minimal confident movements")
    # v2 expansions (Optional — backward compatible)
    approximate_age: Optional[str] = Field(default=None, description="e.g., mid-30s, early-50s")
    ethnicity: Optional[str] = Field(default=None, description="Only if explicitly provided or relevant to the narrative")
    props_carried: Optional[List[str]] = Field(default=None, description="Objects the character carries, e.g., ['5L oil bottle', 'mobile phone']")
    emotional_baseline: Optional[str] = Field(default=None, description="Default emotional state, e.g., calm confidence, nervous energy")


# ---------------------------------------------------------------------------
# Story DNA — captures narrative-level metadata
# ---------------------------------------------------------------------------
class StoryDNA(BaseModel):
    """High-level story metadata that guides tone and progression."""
    genre: str = Field(description="e.g., Comedy, Drama, Inspirational, Product Demo")
    tone: str = Field(description="e.g., Light-hearted, Intense, Aspirational")
    emotional_arc: List[str] = Field(description="Ordered emotional beats, e.g., ['Confusion', 'Overload', 'Realization', 'Confidence']")


# ---------------------------------------------------------------------------
# Camera DNA — top-level default camera style (per-shot can override)
# ---------------------------------------------------------------------------
class CameraDNA(BaseModel):
    """Default camera language for the entire ad. Per-shot camera overrides these."""
    default_lens: str = Field(description="e.g., 35mm prime, 50mm anamorphic")
    default_stabilization: str = Field(description="e.g., gimbal smooth, handheld micro-shake")
    default_style: str = Field(description="e.g., cinéma vérité, locked tripod, steadicam float")


# ---------------------------------------------------------------------------
# Character Profile — supports multi-character narratives
# ---------------------------------------------------------------------------
class CharacterProfile(BaseModel):
    """A single character in the ad."""
    id: str = Field(description="Short identifier, e.g., 'aunty', 'cashier'")
    name: Optional[str] = Field(default=None, description="Display name if relevant")
    role: str = Field(description="e.g., protagonist, antagonist, supporting, voice-only")
    visual_dna: Optional[VisualDNALock] = Field(default=None, description="Appearance details (omit for voice-only characters)")
    persistent: bool = Field(default=True, description="If true, this character's visual DNA must appear consistently across all their scenes")
    appears_in_scenes: Optional[List[str]] = Field(default=None, description="List of shot_ids where this character appears")


# ---------------------------------------------------------------------------
# Prop DNA — persistent objects across scenes
# ---------------------------------------------------------------------------
class PropDNA(BaseModel):
    """Props that must remain visually consistent across scenes."""
    primary_objects: List[str] = Field(description="e.g., ['5L cooking oil bottle', 'mobile phone', 'shopping basket']")


# ---------------------------------------------------------------------------
# Environment Lock
# ---------------------------------------------------------------------------
class EnvironmentLock(BaseModel):
    set_name: str = Field(description="e.g., Spotnxt Command Room Alpha")
    fixed_elements: List[str] = Field(description="Specific items that MUST appear in the background")
    lighting_atmosphere: str = Field(description="Overall lighting vibe, e.g., cinematic cool tones, neon accents")


# ---------------------------------------------------------------------------
# Camera Language (per-shot override)
# ---------------------------------------------------------------------------
class CameraLanguage(BaseModel):
    lens: str = Field(description="e.g., 50mm anamorphic, 24mm wide angle")
    framing: str = Field(description="e.g., Extreme Close-up, Medium Shot, Over-the-shoulder")
    movement: str = Field(description="e.g., static, slow dolly push-in, fast pan left")
    stabilization: str = Field(description="e.g., tripod locked, handheld micro-shake, gimbal smooth")


# ---------------------------------------------------------------------------
# Continuity Anchor
# ---------------------------------------------------------------------------
class ContinuityAnchor(BaseModel):
    anchor_start: str = Field(description="Exact physical state at the start of the shot (e.g., hand lowering from temple)")
    anchor_end: str = Field(description="Exact physical state at the end of the shot (e.g., typing on tablet)")


# ---------------------------------------------------------------------------
# Shot Config — enriched with scene-level context
# ---------------------------------------------------------------------------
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
    # v2 expansions (Optional — backward compatible)
    scene_objective: Optional[str] = Field(default=None, description="WHY this scene exists, e.g., 'Show aunty becoming confused by conflicting advice'")
    primary_character: Optional[str] = Field(default=None, description="Character id who is the focus of this shot")
    emotion: Optional[str] = Field(default=None, description="Dominant emotion in this shot, e.g., 'frustration', 'delight'")
    voiceover_segment: Optional[str] = Field(default=None, description="Exact voiceover or audio cue played during this shot")
    transition_anchor: Optional[str] = Field(default=None, description="Describes the exact visual state at the cut point for seamless continuity, e.g., 'Aunty looking at phone beside cooking oil shelf'")


# ---------------------------------------------------------------------------
# VideoAdPayload — the master output schema
# ---------------------------------------------------------------------------
class VideoAdPayload(BaseModel):
    """The strict JSON payload for the V2 Shot-Based Director Engine"""
    ad_set_id: str
    visual_dna: VisualDNALock
    environment: EnvironmentLock
    audio_script: Dict[str, str] = Field(description="Decoupled TTS script keys: hook, problem, solution, offer, cta")
    edit_timeline: List[ShotConfig]
    detailed_summary: str = Field(description="A human-readable, detailed summary of the visual experience, storytelling, and overall vibe of the video ad.")
    # v2 expansions (Optional — backward compatible)
    story_dna: Optional[StoryDNA] = Field(default=None, description="Narrative metadata: genre, tone, emotional arc")
    camera_dna: Optional[CameraDNA] = Field(default=None, description="Default camera style for the entire ad")
    characters: Optional[List[CharacterProfile]] = Field(default=None, description="All characters appearing in the ad")
    prop_dna: Optional[PropDNA] = Field(default=None, description="Props that must persist visually across scenes")