import sys
import os
import asyncio
sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from services.llm_api import resolve_model_backend

def test_routing():
    print("Testing resolve_model_backend...")
    assert resolve_model_backend("STARTER", "INR", "fast") == "fast"
    assert resolve_model_backend("STARTER", "USD", "fast") == "fast"
    
    # Powerful routing
    assert resolve_model_backend("STARTER", "USD", "powerful") == "powerful"
    assert resolve_model_backend("STARTER", "INR", "powerful") == "fast"
    assert resolve_model_backend("GROWTH", "INR", "powerful") == "powerful"
    assert resolve_model_backend("GROWTH", "USD", "powerful") == "claude"
    assert resolve_model_backend("ENTERPRISE", "INR", "powerful") == "claude"
    assert resolve_model_backend("ENTERPRISE", "USD", "powerful") == "claude"

    print("✅ All routing tests passed.")

if __name__ == "__main__":
    test_routing()
