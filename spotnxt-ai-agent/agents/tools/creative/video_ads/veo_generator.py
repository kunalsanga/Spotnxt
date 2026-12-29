import time
import os
import re
import tempfile
from google import genai
from google.genai import types

# Import the centralized configuration we built
from agents.config import agent_config

# Cross-platform temp directory for renders
RENDER_DIR = os.path.join(tempfile.gettempdir(), "spotnxt_renders")
os.makedirs(RENDER_DIR, exist_ok=True)


def _sanitize_filename(name: str) -> str:
    """Remove special/unicode chars from filenames to avoid FFmpeg issues on Windows."""
    name = name.replace('\u2014', '-').replace('\u2013', '-')
    name = re.sub(r'[^\w\s\-]', '', name)
    name = re.sub(r'[\s]+', '_', name.strip())
    return name

# Initialize the client cleanly using your secure config
client = genai.Client(
    http_options={"api_version": agent_config.VEO_API_VERSION},
    api_key=agent_config.GOOGLE_GENAI_API_KEY,
)

MODEL = agent_config.VEO_MODEL_DEPLOYMENT

def queue_render_jobs(payload: dict) -> list[str]:
    """
    Submits individual scene prompts to the Veo model and waits for completion.
    Returns a list of local file paths for the downloaded MP4s.
    """
    edit_timeline = payload.get('edit_timeline', [])
    print(f"⚙️ [Render Farm] Queueing {len(edit_timeline)} scenes for Veo 3 generation...")
    
    # Ensure the render directory exists
    os.makedirs(RENDER_DIR, exist_ok=True)
    
    clip_paths = []
    
    # ---------------------------------------------------------------
    # Bug #4 fix: Build per-character descriptions from characters[]
    # Falls back to legacy single visual_dna if characters[] is absent
    # ---------------------------------------------------------------
    characters = payload.get("characters") or []
    character_lookup = {}  # id -> description string
    
    if characters:
        for char in characters:
            char_id = char.get("id", "unknown")
            vdna = char.get("visual_dna") or {}
            if not vdna:
                # voice-only character, skip visual description
                character_lookup[char_id] = f"[{char_id}]: Voice-only character (no visual)"
                continue
            desc_parts = [
                f"[{char_id}] ({char.get('role', 'unknown')})",
                f"  Face: {vdna.get('face_id', 'unspecified')}",
                f"  Hair: {vdna.get('hair_signature', 'unspecified')}",
                f"  Wardrobe: {vdna.get('wardrobe_lock', 'unspecified')}",
                f"  Body Language: {vdna.get('body_language_signature', 'unspecified')}",
            ]
            if vdna.get('approximate_age'):
                desc_parts.append(f"  Age: {vdna['approximate_age']}")
            if vdna.get('emotional_baseline'):
                desc_parts.append(f"  Emotional Baseline: {vdna['emotional_baseline']}")
            if vdna.get('props_carried'):
                desc_parts.append(f"  Props: {', '.join(vdna['props_carried'])}")
            if char.get('persistent'):
                desc_parts.append("  ⚠️ PERSISTENT: This character MUST look identical in every scene they appear in.")
            character_lookup[char_id] = "\n".join(desc_parts)
    
    # Legacy fallback: single visual_dna (v1 payloads)
    visual_dna = payload.get("visual_dna", {})
    legacy_avatar_desc = (
        f"Face: {visual_dna.get('face_id')}\n"
        f"Hair: {visual_dna.get('hair_signature')}\n"
        f"Wardrobe: {visual_dna.get('wardrobe_lock')}\n"
        f"Body Language: {visual_dna.get('body_language_signature')}"
    )
    
    # ---------------------------------------------------------------
    # Environment description
    # ---------------------------------------------------------------
    environment_desc = ""
    if "environment" in payload:
        env = payload.get("environment", {})
        environment_desc = (
            f"Set Name: {env.get('set_name')}\n"
            f"Elements: {', '.join(env.get('fixed_elements', []))}\n"
            f"Lighting: {env.get('lighting_atmosphere')}"
        )

    # ---------------------------------------------------------------
    # Prop continuity
    # ---------------------------------------------------------------
    prop_desc = ""
    prop_dna = payload.get("prop_dna")
    if prop_dna and prop_dna.get("primary_objects"):
        prop_desc = (
            "Persistent Props (must appear consistently):\n"
            + "\n".join(f"  - {obj}" for obj in prop_dna["primary_objects"])
        )

    # ---------------------------------------------------------------
    # Camera DNA defaults
    # ---------------------------------------------------------------
    camera_dna = payload.get("camera_dna") or {}

    # Track previous shot's transition_anchor for continuity (Bug #5)
    prev_transition_anchor = None

    # ---------------------------------------------------------------
    # Development Quota Control
    # ---------------------------------------------------------------
    MAX_RENDER_SHOTS = 3  # Set to None for production
    
    if MAX_RENDER_SHOTS is not None:
        edit_timeline = edit_timeline[:MAX_RENDER_SHOTS]
        print(f"⚠️ Development mode active: Limiting render farm to first {MAX_RENDER_SHOTS} shots to conserve quota.")

    for scene in edit_timeline:
        scene_id = scene["shot_id"]
        safe_ad_id = _sanitize_filename(payload['ad_set_id'])
        output_name = os.path.join(RENDER_DIR, f"{safe_ad_id}_scene_{scene_id}.mp4")
        
        # ---------------------------------------------------------------
        # Bug #4 fix: Use per-character visual DNA if available
        # ---------------------------------------------------------------
        primary_char_id = scene.get("primary_character")
        if primary_char_id and primary_char_id in character_lookup:
            character_desc = character_lookup[primary_char_id]
        elif characters:
            # If no primary_character specified but characters exist, include all persistent ones
            persistent_descs = [
                character_lookup[c["id"]]
                for c in characters
                if c.get("persistent") and c["id"] in character_lookup
            ]
            character_desc = "\n\n".join(persistent_descs) if persistent_descs else legacy_avatar_desc
        else:
            character_desc = legacy_avatar_desc

        # ---------------------------------------------------------------
        # Bug #5 fix: Inter-shot continuity prompt
        # ---------------------------------------------------------------
        continuity_prompt = ""
        if prev_transition_anchor:
            continuity_prompt = (
                f"\n⚠️ CONTINUITY FROM PREVIOUS SHOT:\n"
                f"This shot must begin exactly where the previous shot ended.\n"
                f"Previous shot ended with: {prev_transition_anchor}\n"
                f"Maintain the same wardrobe, same location, same lighting, "
                f"same actor identity, and same prop positions.\n"
            )

        # Continuity anchors for this shot
        continuity = scene.get("continuity", {})
        anchor_start = continuity.get("anchor_start", "")
        anchor_end = continuity.get("anchor_end", "")

        # Camera: use per-shot overrides, fall back to camera_dna defaults
        cam = scene.get("camera", {})
        lens = cam.get("lens") or camera_dna.get("default_lens", "unspecified")
        framing = cam.get("framing", "unspecified")
        movement = cam.get("movement", "unspecified")
        stabilization = cam.get("stabilization") or camera_dna.get("default_stabilization", "unspecified")
        
        # ---------------------------------------------------------------
        # Bug #3 fix: Enriched prompt with all storyboard metadata
        # ---------------------------------------------------------------
        prompt = f"""Create a cinematic video clip.

Character Consistency (Must Match):
{character_desc}

Environment Consistency (Must Match):
{environment_desc}
{prop_desc}
{continuity_prompt}
Scene Objective:
{scene.get('scene_objective', 'Not specified')}

Emotion:
{scene.get('emotion', 'Not specified')}

Scene Action:
{scene.get('visual_action')}

Dialogue/Audio Cue:
{scene.get('voiceover_segment', scene.get('associated_audio', 'None'))}

Continuity Anchor Start: {anchor_start}
Continuity Anchor End: {anchor_end}

Camera Direction:
Lens: {lens}
Framing: {framing}
Movement: {movement}
Stabilization: {stabilization}

Transition In: {scene.get('transition_in', 'cut')}
Transition Out: {scene.get('transition_out', 'cut')}
"""
        
        print(f"\n🎬 Generating Scene {scene_id}...")
        
        # ---------------------------------------------------------------
        # Bug #2 fix: Use storyboard duration instead of hardcoded 8
        # Veo accepts integer seconds; clamp to valid range
        # ---------------------------------------------------------------
        storyboard_duration = scene.get("duration_seconds", 8)
        if storyboard_duration <= 4:
            veo_duration = 4
        else:
            veo_duration = 8
        # Note: Veo currently supports 5-8 second clips. Scenes shorter
        # than 5s get generated at 5s (trimmed in post). Scenes longer
        # than 8s get 8s (extended with continuity in a future version).
        
        print(f"   📐 Storyboard duration: {storyboard_duration}s → Veo request: {veo_duration}s")

        video_config = types.GenerateVideosConfig(
            person_generation="allow_all", 
            aspect_ratio="16:9",
            number_of_videos=1,
            duration_seconds=veo_duration,
            resolution="720p",
        )
        
        try:
            operation = client.models.generate_videos(
                model=MODEL,
                prompt=prompt,
                config=video_config,
            )
            
            # Polling Logic
            max_wait = 300  # 5 minutes timeout
            waited = 0
            
            while not operation.done and waited < max_wait:
                print(f"⏳ Waiting for Scene {scene_id} generation... ({waited}s)")
                time.sleep(10)
                waited += 10
                operation = client.operations.get(operation)
                
            if not operation.done:
                print(f"❌ Timeout for Scene {scene_id}. Skipping.")
                continue
                
            result = operation.result
            
            if not result or not result.generated_videos:
                print(f"❌ API returned empty result for Scene {scene_id}.")
                continue
                
            video = result.generated_videos[0].video
            print(f"✅ Scene {scene_id} Generated: {video.uri}")
            
            # Download the file
            client.files.download(file=video)
            
            # Note: The SDK's video object might need to be written to a file manually
            # depending on the exact version you are using. Usually, it returns bytes.
            with open(output_name, "wb") as f:
                f.write(video.video_bytes)
                
            print(f"📁 Saved: {output_name}")
            clip_paths.append(output_name)

            # Update transition anchor for next shot's continuity (Bug #5)
            prev_transition_anchor = scene.get("transition_anchor") or anchor_end
            
        except Exception as e:
            print(f"❌ Error generating Scene {scene_id}: {str(e)}")
            # Continue to the next scene instead of crashing the pipeline

    # ---------------------------------------------------------------
    # Bug #1 fix: Print generation summary
    # ---------------------------------------------------------------
    total_planned = len(edit_timeline)
    total_rendered = len(clip_paths)
    
    print("\n" + "=" * 50)
    print("📊 RENDER FARM SUMMARY")
    print("=" * 50)
    print(f"  Planned shots:   {total_planned}")
    print(f"  Rendered clips:  {total_rendered}")
    print(f"  Failed/Skipped:  {total_planned - total_rendered}")
    print("-" * 50)
    for i, c in enumerate(clip_paths, 1):
        print(f"  {i}. {os.path.basename(c)}")
    print("=" * 50)
    
    if total_rendered == 0:
        print("🚨 WARNING: No clips were rendered! The final video will fail.")
    elif total_rendered < total_planned:
        print(f"⚠️ WARNING: Only {total_rendered}/{total_planned} shots rendered. Final video will have gaps.")
    
    return clip_paths