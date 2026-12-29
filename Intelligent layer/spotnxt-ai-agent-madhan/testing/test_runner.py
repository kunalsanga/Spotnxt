import sys
import os
import json
import asyncio
from datetime import datetime

# Add project root to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from testing.mock_loader import get_initial_state
from agents.subgraphs.audit import audit_workflow

# Helper for JSON serialization
class ReportEncoder(json.JSONEncoder):
    def default(self, obj):
        try:
            return super().default(obj)
        except TypeError:
            return str(obj)

async def run_test():
    print("="*80)
    print("INTELLIGENCE LAYER: MOCK DATA TEST RUNNER")
    print("="*80)
    
    print("\n1. Loading mock data into AgentState...")
    initial_state = get_initial_state()
    
    print("\n2. Invoking LangGraph Audit Workflow (bypassing external APIs)...")
    start_time = datetime.now()
    
    try:
        # Run the workflow
        config = {"configurable": {"thread_id": "test_runner_mock_id"}}
        final_state = await audit_workflow.ainvoke(initial_state, config)
        
        duration = (datetime.now() - start_time).total_seconds()
        print(f"\nWorkflow completed successfully in {duration:.2f} seconds!")
        
        # 3. Extract requested report data
        print("\n3. Extracting Insights and Recommendations...")
        
        report = {
            "test_summary": {
                "campaigns_analyzed": len(final_state.get('ads_data', [])),
                "duration_seconds": duration,
                "status": "SUCCESS"
            },
            "final_report": final_state.get("final_report", {}),
            "objective_aware_issues": final_state.get("objective_aware_issues", []),
            "creative_insights": final_state.get("creative_insights", []),
            "anomalies": final_state.get("anomalies", []),
            "trend_analysis": final_state.get("trend_analysis", {}),
            "google_quality_score": final_state.get("google_quality_score", {}),
            "clarifications": final_state.get("clarifications", [])
        }
        
        # 4. Save to Report File
        report_path = os.path.join(os.path.dirname(__file__), "validation_report.json")
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, cls=ReportEncoder)
            
        print(f"\nReport saved to: {report_path}")
        
    except Exception as e:
        print(f"\nERROR running workflow: {e}")
        import traceback
        traceback.print_exc()
        
        error_report_path = os.path.join(os.path.dirname(__file__), "error_report.txt")
        with open(error_report_path, "w") as f:
            f.write(traceback.format_exc())
        print(f"Error log saved to: {error_report_path}")

if __name__ == "__main__":
    asyncio.run(run_test())
