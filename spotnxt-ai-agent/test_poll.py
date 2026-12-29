import sys
from dotenv import load_dotenv
import os
import time

load_dotenv()
from google import genai
from google.genai import types

client = genai.Client(
    vertexai=True,
    project=os.getenv("GCP_PROJECT_ID"),
    location=os.getenv("GCP_LOCATION")
)

op = client.models.generate_videos(
    model='veo-2.0-generate-001',
    prompt='A test video',
    config=types.GenerateVideosConfig()
)
print("Got op. Polling using while loop...")

try:
    while not op.done:
        print("Polling... Done?", op.done)
        time.sleep(10)
        # In python SDK for google.genai, we usually don't need to re-fetch if we use an operation object that auto-refreshes, or we can use op.result() ?
        # Let's see if op has a method to wait or refresh
        
        # We can just fetch it again using some API
        break
        
    print("Done:", op.done)
    if op.done:
        print("Video bytes:", len(op.response.generated_videos[0].video.video_bytes))
    
    # Try calling .result()
    if callable(getattr(op, "result", None)):
        print("Calling op.result()...")
        res = op.result()
        print("res type:", type(res))
        
except Exception as e:
    import traceback
    traceback.print_exc()
