import json
from .director_llm import generate_cinematic_plan
from .veo_generator import queue_render_jobs
from .video_merger import assemble_final_cut

class VideoDirectorOrchestrator:
    def __init__(self):
        self.system_ready = True

    def execute_pipeline(self, ad_set_id: str, product_details: str, target_audience: dict, hook_direction: str, creative_script: str = None) -> str:
        """Runs the complete end-to-end multi-agent video pipeline."""
        print(f"\n🚀 --- INITIATING VIDEO ENGINE FOR: {ad_set_id} ---")

        # 1. Intelligence Processing (The gpt-5.4-mini Brain)
        payload_dict = generate_cinematic_plan(
            ad_set_id=ad_set_id,
            product_details=product_details,
            target_audience=target_audience,
            hook_direction=hook_direction,
            creative_script=creative_script
        )

        # 2. Execution (Veo Render Farm)
        # The payload is already strictly validated by Pydantic inside director_llm
        clip_paths = queue_render_jobs(payload_dict)
        
        if not clip_paths:
            raise ValueError(
                "Google Veo did not render any clips. "
                "Check API quota, service status, or review the render farm logs."
            )

        # 3. Final Compositing (FFmpeg)
        final_video_url = assemble_final_cut(clip_paths, ad_set_id)

        print(f"✅ --- PIPELINE COMPLETE. ASSET URL: {final_video_url} ---\n")
        return final_video_url

    def execute_pipeline_from_script(self, payload_dict: dict, ad_set_id: str) -> str:
        """Runs the video pipeline starting directly from an existing cinematic script."""
        print(f"\n🚀 --- INITIATING VIDEO ENGINE FROM CUSTOM SCRIPT FOR: {ad_set_id} ---")

        # Skip LLM step!
        # Step 1. Execution (Veo Render Farm)
        clip_paths = queue_render_jobs(payload_dict)
        
        if not clip_paths:
            raise ValueError(
                "Google Veo did not render any clips. "
                "Check API quota, service status, or review the render farm logs."
            )

        # Step 2. Final Compositing (FFmpeg)
        final_video_url = assemble_final_cut(clip_paths, ad_set_id)

        print(f"✅ --- PIPELINE COMPLETE. ASSET URL: {final_video_url} ---\n")
        
        return final_video_url