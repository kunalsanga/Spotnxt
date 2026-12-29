import sys
from dotenv import load_dotenv
import os

load_dotenv()

try:
    from google import genai
    from google.genai import types

    print("google.genai imported successfully!")
    print("Available methods on client.models:", dir(genai.Client().models))
    
    # Try to initialize the client
    client = genai.Client(api_key=os.getenv("GOOGLE_GENAI_API_KEY"))
    
    print("\nAttempting Image Generation...")
    try:
        res = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt='A test cinematic landscape',
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="16:9",
                output_mime_type="image/jpeg"
            )
        )
        print("Image Gen Success! Types:", type(res), getattr(res, "generated_images", "No generated_images"))
    except Exception as e:
        print("Image Gen Error:", str(e))
        
    print("\nAttempting Video Generation...")
    try:
        res2 = client.models.generate_videos(
            model='veo-2.0-generate-001',
            prompt='A test video',
            config=types.GenerateVideosConfig()
        )
        print("Video Gen Success! Types:", type(res2))
    except Exception as e:
        print("Video Gen Error:", str(e))

except ImportError as e:
    print("Import Error:", e)
