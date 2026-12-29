from .schemas import SceneConfig, ScriptConfig

def map_cinematic_scenes(script: ScriptConfig, psychology: dict) -> list[SceneConfig]:
    """Translates the script into high-end visual prompts."""
    print("🎬 [Agent: Director] Planning camera angles and lighting.")
    
    # In production: LLM generates the full array of scenes
    return [
        SceneConfig(
            scene_id=1,
            duration="0-2s",
            visual="Close-up of an exhausted tech founder staring at a red-lined dashboard.",
            camera="Close-up, fast push-in",
            lighting="Dramatic, high contrast, cool tones",
            action="Looking frustrated, then snapping attention to the camera",
            dialogue=script.hook,
            emotion="Urgency and frustration"
        ),
        SceneConfig(
            scene_id=2,
            duration="2-4s",
            visual="Split screen: manual spreadsheets vs. a clean, Apple-inspired automated dashboard.",
            camera="Static wide",
            lighting="Bright, minimalist, studio lighting",
            action="Relieved sigh, relaxing into chair",
            dialogue=script.problem,
            emotion="Relief"
        )
    ]