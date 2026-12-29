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

    async def generate_video(self, prompt: str) -> bytes:
        """
        Calls the Veo 3.1 model to generate a video based on the prompt.
        Returns the raw video bytes.
        """
        if not self.model:
            raise RuntimeError("Vertex AI Veo model is not properly initialized.")

        logger.info(f"[VERTEX_AI] Starting video generation for prompt: '{prompt[:50]}...'")
        
        try:
            # Note: Depending on the specific Veo model version, the output format might differ.
            # Usually, GenerativeModel.generate_content returns a response object where 
            # the video payload is either in response.candidates[0].content.parts[0].inline_data.data
            # or it requires a specific generation config.
            
            # The standard call based on the TL's snippet:
            response = self.model.generate_content(prompt)
            
            # Extracting the video bytes. 
            # We assume it returns inline_data for the video.
            if not response.candidates:
                raise ValueError("No candidates returned from Vertex AI.")
                
            part = response.candidates[0].content.parts[0]
            
            if hasattr(part, "inline_data") and part.inline_data:
                video_bytes = part.inline_data.data
                logger.info("[VERTEX_AI] ✅ Video generated successfully.")
                return video_bytes
            else:
                logger.error(f"[VERTEX_AI] Unexpected response structure: {response}")
                raise ValueError("Response did not contain inline video data.")
                
        except Exception as e:
            logger.error(f"[VERTEX_AI] Video generation failed: {e}")
            raise e

# Create a singleton instance for use across the application
veo_generator = VertexVideoGenerator()
