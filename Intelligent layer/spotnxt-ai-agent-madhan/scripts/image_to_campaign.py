import base64
import os
import asyncio
import json
import sys
import argparse
from typing import Dict, Any

# Add project root to path
sys.path.append(os.getcwd())

# Ensure environment is loaded from .env
from dotenv import load_dotenv
load_dotenv()

from services.extraction.document_intelligence import analyze_image
from services.meta.campaign_generator import generate_campaign_from_goal
from agents.subgraphs.document_processor import _map_intents_to_campaign_params

async def run_image_to_campaign(image_path: str):
    """
    Full pipeline: 
    1. Read Image
    2. Analyze Image (multimodal vision)
    3. Map extracted details to campaign params
    4. Generate full campaign structure
    5. Print final JSON
    """
    if not os.path.exists(image_path):
        print(json.dumps({"error": f"Image path '{image_path}' not found."}, indent=2))
        return

    # 1. Read and Encode Image
    with open(image_path, "rb") as f:
        image_bytes = f.read()
    image_b64 = base64.b64encode(image_bytes).decode('utf-8')

    filename = os.path.basename(image_path)

    try:
        # 2. Vision Analysis
        print(f"--- [Step 1/3] Analyzing image with Vision AI: {filename} ---", flush=True)
        understanding = await analyze_image(
            image_b64=image_b64,
            filename=filename,
            metadata={"source": "cli_test_script"}
        )
        print(f"--- [Step 1/3] Complete. Detected type: {understanding.document_type} (Confidence: {understanding.confidence:.2f}) ---", flush=True)
        
        # 3. Map to Campaign Params
        print(f"--- [Step 2/3] Mapping visual details to campaign parameters ---", flush=True)
        extracted_data = understanding.extracted_data
        intents = understanding.detected_intents
        params = _map_intents_to_campaign_params(extracted_data, intents)
        
        # Ensure we have a goal
        goal = params.get("business_goal") or understanding.summary
        audience = params.get("target_audience") or "general audience based on the creative"
        
        print(f"--- [Step 2/3] Mapped Goal: '{goal[:60]}...' ---", flush=True)
        print(f"--- [Step 3/3] Generating full multi-set campaign (this may take 30-60s) ---", flush=True)

        # 4. Generate Campaign
        campaign = await generate_campaign_from_goal(
            business_goal=goal,
            audience=audience,
            location=params.get("location", "IN"),
            total_budget=float(params.get("total_budget", 100.0)),
            currency_code=params.get("currency_code", "USD"),
            objective=params.get("objective")
        )
        print("--- [Step 3/3] Success! Campaign Structure Generated. ---", flush=True)

        # 5. Output Result
        output = {
            "status": "success",
            "vision_analysis": understanding.model_dump(),
            "detected_params": params,
            "generated_campaign": campaign
        }
        
        # We use print with no flush here as it's the final large block
        print("\n" + json.dumps(output, indent=2))

    except Exception as e:
        print(json.dumps({
            "status": "error",
            "message": str(e),
        }, indent=2))

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Image to Campaign JSON Utility")
    parser.add_argument("image", help="Path to the advertisement image file")
    args = parser.parse_args()

    # Enforce UTF-8 output on Windows
    if sys.platform == "win32":
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    asyncio.run(run_image_to_campaign(args.image))
