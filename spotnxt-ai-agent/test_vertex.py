import sys
from dotenv import load_dotenv
import os
import time

load_dotenv()
from google import genai
from google.genai import types

print("Using Vertex AI initialization...")
try:
    client = genai.Client(
        vertexai=True,
        project=os.getenv("GCP_PROJECT_ID"),
        location=os.getenv("GCP_LOCATION")
    )
    
    print("\nAttempting Image Generation via Vertex...")
    res = client.models.generate_images(
        model='imagen-3.0-generate-001',
        prompt='A test cinematic landscape',
        config=types.GenerateImagesConfig(
            number_of_images=1,
            aspect_ratio="16:9",
            output_mime_type="image/jpeg"
        )
    )
    print("Vertex Image Gen Success!")
    
    print("\nAttempting Video Gen via Vertex...")
    res2 = client.models.generate_videos(
        model='veo-2.0-generate-001',
        prompt='A test video',
        config=types.GenerateVideosConfig()
    )
    print("Vertex Video Gen op name:", res2.name)
    
except Exception as e:
    print("Vertex Error:", str(e))
