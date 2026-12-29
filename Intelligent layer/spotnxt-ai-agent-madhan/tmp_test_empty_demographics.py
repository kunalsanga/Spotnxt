import sys
import os
import logging

logging.basicConfig(level=logging.INFO, format='%(message)s')
sys.path.append(os.getcwd())

from agents.tools.analysis.signals import SignalAggregator

def test_empty_demographics():
    state = {
        "audience_demographics_list": [],
        "ai_generated_report": {
            "summary": {"health_score": 80, "health_grade": "B"},
            "data_table": [{"campaign_name": "Test", "spend": "$150", "ctr": "1.2%"}]
        }
    }
    
    print("Running SignalAggregator.aggregate with empty demo data...")
    signals = SignalAggregator.aggregate(state)
    
    print("\nLLM Context Output:")
    print("-" * 40)
    print(signals.to_llm_context())
    print("-" * 40)
    
    assert signals.demographics is not None
    assert signals.demographics.has_data is False
    assert signals.demographics.total_records == 0
    
    print("\n✅ Verification Successful for Empty Data!")

if __name__ == "__main__":
    test_empty_demographics()
