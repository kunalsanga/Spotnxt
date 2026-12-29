import asyncio
import os
import base64
from dotenv import load_dotenv

# Load env vars first
load_dotenv()

from services.meta.image_generator import generate_dalle_image_b64

async def main():
    print("Testing DALL-E Azure OpenAI Image Generation...")
    
    api_key = os.getenv("AZURE_OPENAI_IMAGE_KEY")
    if not api_key or api_key == "<your-api-key>":
        print("ERROR: Please replace '<your-api-key>' with your actual Azure API key in the .env file.")
        return

    prompt = "A cute baby polar bear in a snowy landscape, highly detailed 4k"
    print(f"Generating image for prompt: '{prompt}'")
    
    b64_data = await generate_dalle_image_b64(prompt=prompt)
    
    if b64_data:
        print("SUCCESS: Image generated successfully! Saving to output_dalle_test.png...")
        image_bytes = base64.b64decode(b64_data)
        with open("output_dalle_test.png", "wb") as f:
            f.write(image_bytes)
        print("SUCCESS: Saved successfully to output_dalle_test.png")
    else:
        print("ERROR: Failed to generate image.")

if __name__ == "__main__":
    asyncio.run(main())
