import os
import sys
import json
import time

# Add the root directory to the system path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import ONLY the LLM brain, not the full orchestrator
from agents.tools.creative.video_ads.director_llm import generate_cinematic_plan

def run_llm_test():
    print("🧪 --- STARTING LLM DIRECTOR DEBUG TEST ---")
    
    # Mock Data
    mock_ad_set_id = "test_ad_gpt_5_4"
    mock_product_details = "Spotnxt: An autonomous AI agent army that replaces manual performance marketing."
    mock_target_audience = {
        "interests": "Growth Marketing, E-commerce Founders, SaaS",
        "age": "28-45",
        "gender": "All",
        "geography": "Global"
    }
    mock_hook_direction = "Frustration with burning cash on manual ad ops. Need to save time and increase ROAS."

    print("🚀 Firing generate_cinematic_plan() to Azure OpenAI...")
    start_time = time.time()
    
    try:
        # Call the LLM directly
        payload = generate_cinematic_plan(
            ad_set_id=mock_ad_set_id,
            product_details=mock_product_details,
            target_audience=mock_target_audience,
            hook_direction=mock_hook_direction
        )
        
        elapsed_time = round(time.time() - start_time, 2)
        print(f"\n🎉 --- LLM SUCCESS ({elapsed_time}s) ---")
        print("\n👇 THIS IS THE STRICT JSON HEADING TO THE VEO ENGINE 👇\n")
        
        # Pretty-print the validated JSON
        print(json.dumps(payload, indent=2))
        
    except Exception as e:
        print("\n❌ --- LLM CRASHED ---")
        print(f"Error Details: {str(e)}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    run_llm_test()