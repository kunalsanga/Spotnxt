import sys
from dotenv import load_dotenv
import os
import time

load_dotenv()
from google import genai
from google.genai import types

client = genai.Client(api_key=os.getenv("GOOGLE_GENAI_API_KEY"))

print("\nAttempting Image Generation 001...")
try:
    res = client.models.generate_images(
        model='imagen-3.0-generate-001',
        prompt='A test cinematic landscape',
        config=types.GenerateImagesConfig(
            number_of_images=1,
            aspect_ratio="16:9",
            output_mime_type="image/jpeg"
        )
    )
    print("Image Gen 001 Success! Types:", type(res))
except Exception as e:
    print("Image Gen 001 Error:", str(e))

print("\nAttempting Video Polling...")
try:
    res2 = client.models.generate_videos(
        model='veo-2.0-generate-001',
        prompt='A test video',
        config=types.GenerateVideosConfig()
    )
    print("Video op name:", getattr(res2, "name", "None"))
    print("Video op done:", getattr(res2, "done", "None"))
    
    # Try polling
    for _ in range(3):
        res2 = client.operations.get(operation_id=res2.name)
        print("Polled op done:", getattr(res2, "done", "None"))
        if getattr(res2, "done", False):
            print("Video bytes:", len(res2.response.generated_videos[0].video.video_bytes))
            break
        time.sleep(2)
        
except Exception as e:
    print("Video Poll Error:", str(e))
