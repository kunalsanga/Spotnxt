import os
import sys
import time

# Add the root directory to the system path so Python can find the 'agents' module
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.tools.creative.video_ads.orchestrator import VideoDirectorOrchestrator

def run_debug_test():
    print("🧪 --- STARTING VIDEO PIPELINE DEBUG TEST ---")
    
    # 1. Mock Data (Simulating what the UI would send)
    mock_ad_set_id = "debug_ad_001"
    mock_product_details = "Spotnxt: An autonomous AI agent army that replaces manual performance marketing."
    mock_target_audience = {
        "interests": "Growth Marketing, E-commerce Founders, SaaS",
        "age": "28-45",
        "gender": "All",
        "geography": "Global"
    }
    mock_hook_direction = "Frustration with burning cash on manual ad ops."

    print(f"📦 Input Data Loaded for Ad Set: {mock_ad_set_id}")

    # 2. Instantiate the Orchestrator
    try:
        orchestrator = VideoDirectorOrchestrator()
    except Exception as e:
        print(f"\n❌ FAILED TO INITIALIZE ORCHESTRATOR: {e}")
        print("Check your agents/config.py and .env file.")
        return

    # 3. Execute the Pipeline
    print("\n🚀 Firing execute_pipeline()...")
    start_time = time.time()
    
    try:
        final_video_url = orchestrator.execute_pipeline(
            ad_set_id=mock_ad_set_id,
            product_details=mock_product_details,
            target_audience=mock_target_audience,
            hook_direction=mock_hook_direction
        )
        
        elapsed_time = round(time.time() - start_time, 2)
        print("\n🎉 --- PIPELINE SUCCESS ---")
        print(f"⏱️ Total Execution Time: {elapsed_time} seconds")
        print(f"🎬 Final Video Output: {final_video_url}")
        
    except Exception as e:
        print("\n❌ --- PIPELINE CRASHED ---")
        print(f"Error Details: {str(e)}")
        
        # This will help us trace exactly which file caused the crash
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    run_debug_test()