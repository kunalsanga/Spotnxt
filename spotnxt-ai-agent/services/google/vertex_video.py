import os
import logging
import vertexai
from vertexai.preview.generative_models import GenerativeModel

logger = logging.getLogger(__name__)

class VertexVideoGenerator:
    """
    Handles video generation using Google's Vertex AI (Veo 3.1).
    """
    def __init__(self):
        self.project_id = os.getenv("GCP_PROJECT_ID")
        self.location = os.getenv("GCP_LOCATION", "us-central1")
        
        if not self.project_id:
            logger.warning("[VERTEX_AI] GCP_PROJECT_ID is not set in .env")
            
        try:
            # Initialize the Vertex AI SDK. 
            # It automatically picks up GOOGLE_APPLICATION_CREDENTIALS from the environment.
            vertexai.init(project=self.project_id, location=self.location)
            # Load the specific Veo model
            self.model = GenerativeModel("veo-3.1-fast-generate-001")
            logger.info(f"[VERTEX_AI] Successfully initialized Veo 3.1 model for project {self.project_id}")
        except Exception as e:
            logger.error(f"[VERTEX_AI] Failed to initialize Vertex AI: {e}")
            self.model = None

    async def generate_video(self, prompt: str, user_tier: str = "STARTER", db=None, user=None) -> bytes:
        """
        Calls the Veo 3.1 model to generate a video based on the prompt.
        Returns the raw video bytes.
        """
        # --- ROUTING & METERING ---
        if user_tier == "STARTER":
            logger.warning("[VERTEX_AI] Video generation blocked for STARTER tier.")
            raise ValueError("Video generation is not available on the Starter plan. Please upgrade to Growth.")
            
        usage_log_id = None
        if db and user:
            from services.plan_service import reserve_credits, commit_credits, refund_credits
            import time
            # 1. RESERVE CREDITS (Base cost: 250)
            log_entry = reserve_credits(db, user, "veo_video_render", 250)
            usage_log_id = log_entry.id
            start_time = time.time()
        # --------------------------
        
        if not self.model:
            if usage_log_id: refund_credits(db, usage_log_id, "Vertex AI Veo model is not initialized.")
            raise RuntimeError("Vertex AI Veo model is not properly initialized.")

        logger.info(f"[VERTEX_AI] Starting video generation for prompt: '{prompt[:50]}...'")
        
        try:
            # Note: Depending on the specific Veo model version, the output format might differ.
            response = self.model.generate_content(prompt)
            
            if not response.candidates:
                raise ValueError("No candidates returned from Vertex AI.")
                
            part = response.candidates[0].content.parts[0]
            
            if hasattr(part, "inline_data") and part.inline_data:
                video_bytes = part.inline_data.data
                logger.info("[VERTEX_AI] ✅ Video generated successfully.")
                
                # 2a. COMMIT CREDITS
                if usage_log_id:
                    exec_time = time.time() - start_time
                    commit_credits(db, usage_log_id, final_cost=250, model="veo-3.1-fast-generate-001", execution_time=exec_time)
                
                return video_bytes
            else:
                raise ValueError("Response did not contain inline video data.")
                
        except Exception as e:
            logger.error(f"[VERTEX_AI] Video generation failed: {e}")
            # 2b. REFUND CREDITS ON FAILURE
            if usage_log_id:
                refund_credits(db, usage_log_id, str(e))
            raise e

# Create a singleton instance for use across the application
veo_generator = VertexVideoGenerator()
