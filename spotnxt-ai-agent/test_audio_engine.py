import asyncio
import os
import uuid
from dotenv import load_dotenv
from services.video_ads.engines.audio import AudioEngine

load_dotenv()

async def test():
    script = (
        "[HOOK 0-2.5s] Want to launch high-converting ad campaigns in minutes?\n"
        "[PROBLEM 2.5-5.0s] Stop wasting hours designing ads and scripting voiceovers.\n"
        "[REVEAL 5.0-7.5s] Meet SpotNXT. The AI operating system for advertising.\n"
        "[DEMO 7.5-10.0s] It automatically generates scripts, storyboards, and realistic voiceovers.\n"
        "[PROOF 10.0-12.5s] Scale fast across Meta and Google Ads with one click.\n"
        "[CTA 12.5-15.0s] SpotNXT. From idea to live campaign in minutes. Try now."
    )
    workflow_id = str(uuid.uuid4())
    print(f"Testing AudioEngine.synthesise with workflow_id: {workflow_id}...")
    
    try:
        result = await AudioEngine.synthesise(script, workflow_id, language="ta-IN")
        print("\nSynthesis Result:")
        for k, v in result.items():
            print(f"  {k}: {v}")
    except Exception as e:
        print("Synthesis failed with error:", e)

if __name__ == "__main__":
    asyncio.run(test())
