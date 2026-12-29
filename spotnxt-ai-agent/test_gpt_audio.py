import asyncio
import base64
import os
from dotenv import load_dotenv
from openai import AsyncAzureOpenAI

load_dotenv()

async def test():
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_POWERFUL")
    key = os.getenv("AZURE_OPENAI_KEY_POWERFUL")
    api_version = "2025-01-01-preview"  # API version supporting audio output
    deployment = "gpt-audio-1.5"

    print("Connecting to powerful endpoint:", endpoint)
    
    client = AsyncAzureOpenAI(
        api_key=key,
        api_version=api_version,
        azure_endpoint=endpoint,
    )

    try:
        print("Sending chat completion request with audio modality...")
        response = await client.chat.completions.create(
            model=deployment,
            modalities=["text", "audio"],
            audio={"voice": "alloy", "format": "mp3"},
            messages=[
                {"role": "user", "content": "Say hello in Tamil and English, and tell me that SpotNXT is ready."}
            ]
        )
        print("Received response!")
        message = response.choices[0].message
        print("Transcript:", message.audio.id if hasattr(message.audio, "id") else "No transcript")
        
        if hasattr(message, "audio") and message.audio:
            audio_data = getattr(message.audio, "data", None)
            if audio_data:
                audio_bytes = base64.b64decode(audio_data)
                with open("test_audio.wav", "wb") as f:
                    f.write(audio_bytes)
                print("Saved audio response to test_audio.wav!")
                print("Transcript:", getattr(message.audio, "transcript", "No transcript field"))
            else:
                print("Audio object found but no data bytes present.")
        else:
            print("Response choices message has no audio attribute:", dir(message))
            
    except Exception as e:
        print("Error encountered:", e)

if __name__ == "__main__":
    asyncio.run(test())
