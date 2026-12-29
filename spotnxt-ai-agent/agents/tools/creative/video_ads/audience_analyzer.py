def extract_psychology(product_details: str, target_audience: dict) -> dict:
    """Infers pain points, desires, and emotional triggers for D2C/SME audiences."""
    print(f"🧠 [Agent: Psychologist] Analyzing audience: {target_audience.get('Interests')}")
    
    # In production: Replace with LLM call returning JSON
    return {
        "pain_points": ["High CAC", "Wasting ad spend on manual operations"],
        "desires": ["Automated growth", "Predictable ROAS"],
        "emotional_trigger": "Relief from marketing burnout",
        "scroll_stopper": "Visual of a stressed founder finding a simple solution."
    }