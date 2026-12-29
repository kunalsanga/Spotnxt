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

res2 = client.models.generate_videos(
    model='veo-2.0-generate-001',
    prompt='A test video',
    config=types.GenerateVideosConfig()
)
print("Vertex Video Gen op:", type(res2))
print("Available methods on op:", dir(res2))
