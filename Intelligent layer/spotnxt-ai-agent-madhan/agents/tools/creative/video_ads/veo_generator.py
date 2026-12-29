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

# Initialize the client cleanly using your Vertex AI config
client = genai.Client(
    vertexai=True,
    project="image-generation-492417",
    location="us-central1",
)

MODEL = "veo-3.1-generate-001"

def queue_render_jobs(payload: dict) -> list[str]:
    """
    Submits individual scene prompts to the Veo model and waits for completion.
    Returns a list of local file paths for the downloaded MP4s.
    """
    print(f"⚙️ [Render Farm] Queueing {len(payload.get('edit_timeline', []))} scenes for Veo 3 generation...")
    
    # Ensure the render directory exists
    os.makedirs(RENDER_DIR, exist_ok=True)
    
    clip_paths = []
    
    visual_dna = payload.get("visual_dna", {})
    
    # Format DNA into flowing sentences rather than bullet points
    avatar_desc = ""
    if visual_dna:
        avatar_desc = (
            f"The main subject has a face described as {visual_dna.get('face_id', 'standard')}, "
            f"hair styled as {visual_dna.get('hair_signature', 'standard')}, "
            f"wearing {visual_dna.get('wardrobe_lock', 'standard')}, "
            f"with body language showing {visual_dna.get('body_language_signature', 'standard')}."
        )
    
    environment_desc = ""
    if "environment" in payload:
        env = payload.get("environment", {})
        fixed = ", ".join(env.get('fixed_elements', []))
        environment_desc = (
            f"The set is a {env.get('set_name', 'location')} featuring {fixed}. "
            f"The lighting and atmosphere is {env.get('lighting_atmosphere', 'natural')}."
        )

    for scene in payload.get("edit_timeline", []):
        scene_id = scene["shot_id"]
        safe_ad_id = _sanitize_filename(payload['ad_set_id'])
        output_name = os.path.join(RENDER_DIR, f"{safe_ad_id}_scene_{scene_id}.mp4")
        
        # 1. Assemble a flowing, Hollywood-style cinematic paragraph (Veo hates JSON/lists)
        # We focus on the exact action and camera movement first.
        prompt = (
            f"A premium, cinematic Hollywood-style video. "
            f"Camera direction: {scene.get('camera', {}).get('movement', 'smooth')} movement with {scene.get('camera', {}).get('framing', 'medium')} framing, "
            f"shot on a {scene.get('camera', {}).get('lens', 'standard')} lens featuring {scene.get('camera', {}).get('stabilization', 'steady')} stabilization. "
            f"The primary action happening in this specific shot is: {scene.get('visual_action')} "
        )
        
        # We append the global DNA at the end as "aesthetic guidance" rather than a strict bullet list. 
        # This prevents the AI from hallucinating every brand element into scene 1.
        if environment_desc:
            prompt += f"The overarching environment aesthetic features: {environment_desc}. "
        if avatar_desc:
            prompt += f"Subject details (if visible in this shot): {avatar_desc}."
            
        # Clean up excessive newlines or spaces to make it a single flowing string
        prompt = re.sub(r'\s+', ' ', prompt).strip()
        
        print(f"\n🎬 Generating Scene {scene_id}...")
        
        # 2. Trigger the GenAI SDK using Vertex AI approach
        source_kwargs = {"prompt": prompt}
        
        # Check if user provided an image reference in the scene or visual DNA
        ref_b64 = scene.get("reference_image_b64") or visual_dna.get("reference_image_b64")
        if ref_b64:
            import base64
            try:
                if "," in ref_b64:
                    ref_b64 = ref_b64.split(",")[1]
                img_bytes = base64.b64decode(ref_b64)
                # Infer mime type from the string if possible, default to jpeg
                mime = "image/png" if "png" in scene.get("reference_image_b64", "")[:30] else "image/jpeg"
                source_kwargs["image"] = types.Image(image_bytes=img_bytes, mime_type=mime)
                print(f"🖼️ Appended reference image to Scene {scene_id} prompt.")
            except Exception as e:
                print(f"⚠️ Failed to decode reference image: {e}")

        source = types.GenerateVideosSource(**source_kwargs)
        
        # Veo strictly requires 8 seconds on Vertex AI. Any other number crashes the API immediately.
        video_config = types.GenerateVideosConfig(
            aspect_ratio="16:9",
            number_of_videos=1, # Keep as 1 to stitch them correctly later
            duration_seconds=8,
            person_generation="allow_all", 
            resolution="1080p",
        )
        
        try:
            operation = client.models.generate_videos(
                model=MODEL,
                source=source,
                config=video_config,
            )
            
            # 3. Polling Logic (from your original vid_gen.py)
            max_wait = 300  # Increased to 5 minutes to be safe with production queues
            waited = 0
            
            while not operation.done and waited < max_wait:
                print(f"⏳ Waiting for Scene {scene_id} generation... ({waited}s)")
                time.sleep(10)
                waited += 10
                operation = client.operations.get(operation)
                
            if not operation.done:
                print(f"❌ Timeout for Scene {scene_id}. Skipping.")
                continue # Skip this clip but don't crash the whole pipeline
                
            result = operation.result
            
            if not result or not result.generated_videos:
                print(f"❌ API returned empty result for Scene {scene_id}.")
                continue
                
            video = result.generated_videos[0].video
            # Note: Vertex AI returns the raw video bytes directly in the object.
            # It does not support the developer 'client.files.download' method.
            with open(output_name, "wb") as f:
                f.write(video.video_bytes) 
                
            print(f"📁 Saved: {output_name}")
            clip_paths.append(output_name)
            
        except Exception as e:
            print(f"❌ Error generating Scene {scene_id}: {str(e)}")
            # In a resilient system, we log the error and might retry, 
            # but for now, we continue to the next scene.
            
        print(f"⏱️ Waiting 10 seconds before queuing the next scene to prevent rate-limits...")
        time.sleep(10)
            
    return clip_paths