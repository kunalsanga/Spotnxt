import os
import base64
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

endpoint = os.getenv("AZURE_OPENAI_IMAGE_ENDPOINT")
deployment_name = os.getenv("AZURE_OPENAI_IMAGE_DEPLOYMENT", "gpt-image-2")
api_key = os.getenv("AZURE_OPENAI_IMAGE_KEY")

print(f"Endpoint: {endpoint}")
print(f"Deployment: {deployment_name}")
print("Calling DALL-E (Sync)... this can take up to 60 seconds.")

client = OpenAI(
    base_url=endpoint,
    api_key=api_key,
    timeout=120.0
)

try:
    img = client.images.generate(
        model=deployment_name,
        prompt="A cute baby polar bear",
        n=1,
        size="1024x1024",
    )

    if img.data[0].b64_json:
        image_bytes = base64.b64decode(img.data[0].b64_json)
        with open("output_sync.png", "wb") as f:
            f.write(image_bytes)
        print("Success! Saved as output_sync.png")
    elif img.data[0].url:
        print(f"Success! Image URL: {img.data[0].url}")
    else:
        print("No image data found.")
except Exception as e:
    print(f"Error: {e}")
