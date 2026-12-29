import asyncio
import json
import sys
import codecs
from pprint import pprint

# Force UTF-8 output to prevent Windows console Unicode errors with emojis
if sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout = codecs.getwriter("utf-8")(sys.stdout.detach())

# Import the signal schemas and aggregator
from agents.tools.analysis.signals.signal_aggregator import SignalAggregator

def run_demo():
    print("[DEMO] Running Intelligence Layer (Signal Architecture) Demo...\n")
    
    # 1. Create a mock AgentState representing the output of various disconnected tools/modules
    mock_state = {
        "ai_generated_report": {
            "summary": {
                "health_score": 45,
                "health_grade": "D",
                "overview": "Campaigns are active but struggling with conversions."
            },
            "issues": [
                {"severity": "critical", "description": "High CPC across the board."},
                {"severity": "warning", "description": "Frequency is creeping up."}
            ],
            "data_table": [
                {
                    "primary_label": "CTR",
                    "primary_value": "0.85%",
                    "spend": "$150.00",
                    "impressions": 10500,
                    "clicks": 89,
                    "conversions": 0,
                    "roas": 0.0,
                    "cpc": 1.68,
                    "cpm": 14.28
                }
            ]
        },
        "meta_pixel_data": {
            "is_healthy": False,
            "events_firing": ["PageView", "ViewContent"],
            "missing_events": ["Purchase", "AddToCart"],
            "funnel_data": {
                "PageView": 1000,
                "AddToCart": 50,
                "Purchase": 0
            },
            "last_fired_days_ago": 1
        },
        "sentiment_data": {
            "total_comments": 45,
            "health_score": 40,
            "dominant_emotion": "frustration",
            "emotion_zone": "red",
            "top_issue": "Scam/Trust",
            "urgent_actions_needed": 3,
            "controversy_index": 0.8
        },
        "creative_data": {
            "total_creatives": 12,
            "issues_detected": 8,
            "weak_hooks": 5,
            "dominant_framework": "AIDA",
            "ugc_ratio": 15.0,
            "framework_usage": {"AIDA": 10, "PAS": 2}
        },
        "rules_diagnostics": {
            "total_issues": 3,
            "critical_issues": [
                {"issue": "Zero Conversions", "fix": "Check Pixel and Landing Page"}
            ],
            "warning_issues": [
                {"issue": "Low UGC Ratio", "fix": "Add more UGC creatives"}
            ]
        },
        "deep_diagnosis": {
            "overall_assessment": "The account is suffering from severe creative fatigue and strong competitor bidding on key terms.",
            "diagnosed_issues": [
                {"severity": "critical", "issue": "Competitor outbidding on branded terms", "fix": "Increase manual bids"}
            ]
        },
        "competitor_recommendations": "Competitors are heavily discounting their products. We recommend running a limited-time flash sale.",
        "competitor_search_term": "premium athletic wear",
        "trend_analysis_results": {
            "camp_1": {"ctr": {"current": 0.8, "change_percent": -15.5}, "cpc": {"current": 2.1, "change_percent": 10.2}}
        },
        "document_understanding": {
            "document_type": "brand guidelines",
            "detected_intents": ["ensure premium tone", "no discount messaging"]
        },
        "audience_demographics_list": [
            {"breakdown_type": "age", "breakdown_value": "25-34", "spend": 120.0, "ctr": 1.2},
            {"breakdown_type": "gender", "breakdown_value": "female", "spend": 90.0, "ctr": 1.4},
            {"breakdown_type": "publisher_platform", "breakdown_value": "instagram", "spend": 110.0, "ctr": 1.5}
        ]
    }

    print("[STEP 1] Raw disconnected data in AgentState (Mocked):")
    print("- Performance metrics (High spend, 0 conversions, low CTR)")
    print("- Pixel status (Purchase event missing)")
    print("- Sentiment (Frustration, Scam/Trust issues)")
    print("- Creative metrics (Weak hooks, low UGC)")
    print("-" * 50 + "\n")

    # 2. Run the Signal Aggregator (Extraction & Correlation)
    print("[STEP 2] Running SignalAggregator (Extracting schemas & detecting correlations)...")
    aggregated_signals = SignalAggregator.aggregate(mock_state)
    
    # 3. View the Context that will be injected into the LLM
    print("\n[STEP 3] Final Context Injected to the LLM ('main_brain.py'):\n")
    llm_context = aggregated_signals.to_llm_context()
    print(llm_context)

if __name__ == "__main__":
    run_demo()
