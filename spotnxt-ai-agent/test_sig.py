import sys
from dotenv import load_dotenv
import os

load_dotenv()
from google import genai

client = genai.Client(
    vertexai=True,
    project=os.getenv("GCP_PROJECT_ID"),
    location=os.getenv("GCP_LOCATION")
)

help(client.operations.get)
