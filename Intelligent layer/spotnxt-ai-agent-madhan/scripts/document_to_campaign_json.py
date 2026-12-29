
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

from services.extraction.document_intelligence import analyze_document
from services.meta.campaign_generator import generate_campaign_from_goal
from agents.subgraphs.document_processor import _map_intents_to_campaign_params

async def run_document_to_campaign(file_path: str):
    """
    Full pipeline for Documents: 
    1. Read File
    2. Analyze Document (AI analysis)
    3. Map extracted details to campaign params
    4. Generate full campaign structure
    5. Print final JSON
    """
    if not os.path.exists(file_path):
        print(json.dumps({"error": f"File path '{file_path}' not found."}, indent=2))
        return

    # 1. Read File
    with open(file_path, "r", encoding="utf-8") as f:
        raw_text = f.read()

    filename = os.path.basename(file_path)
    file_type = filename.split(".")[-1] if "." in filename else "txt"

    try:
        # 2. Document Analysis
        print(f"--- [Step 1/3] Analyzing document with AI: {filename} ---", flush=True)
        understanding = await analyze_document(
            raw_text=raw_text,
            filename=filename,
            file_type=file_type,
            metadata={"source": "cli_test_script"}
        )
        print(f"--- [Step 1/3] Complete. Detected type: {understanding.document_type} (Confidence: {understanding.confidence:.2f}) ---", flush=True)
        
        # 3. Map to Campaign Params
        print(f"--- [Step 2/3] Mapping details to campaign parameters ---", flush=True)
        extracted_data = understanding.extracted_data
        intents = understanding.detected_intents
        params = _map_intents_to_campaign_params(extracted_data, intents)
        
        # Ensure we have a goal
        goal = params.get("business_goal") or understanding.summary
        audience = params.get("target_audience") or "general audience based on the document"
        
        print(f"--- [Step 2/3] Mapped Goal: '{goal[:60]}...' ---", flush=True)
        print(f"--- [Step 3/3] Generating full multi-set campaign (this may take 30-60s) ---", flush=True)

        # 4. Generate Campaign
        campaign = await generate_campaign_from_goal(
            business_goal=goal,
            audience=audience,
            location=params.get("location", "IN"),
            total_budget=float(params.get("total_budget", 1000.0)), # Defaulting to 1000 for document test
            currency_code=params.get("currency_code", "INR"),       # Defaulting to INR as per sample.txt
            objective=params.get("objective")
        )
        print("--- [Step 3/3] Success! Campaign Structure Generated. ---", flush=True)

        # 5. Output Result
        output = {
            "status": "success",
            "document_analysis": understanding.model_dump(),
            "detected_params": params,
            "generated_campaign": campaign
        }
        
        # We use print with no flush here as it's the final large block
        print("\n" + json.dumps(output, indent=2))

    except Exception as e:
        import traceback
        traceback.print_exc()
        print(json.dumps({
            "status": "error",
            "message": str(e),
        }, indent=2))

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI Document to Campaign JSON Utility")
    parser.add_argument("file", help="Path to the document file")
    args = parser.parse_args()

    # Enforce UTF-8 output on Windows
    if sys.platform == "win32":
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    asyncio.run(run_document_to_campaign(args.file))
