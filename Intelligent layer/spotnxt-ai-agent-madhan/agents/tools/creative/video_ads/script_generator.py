from .schemas import ScriptConfig

def generate_performance_script(hook_direction: str, psychology: dict) -> ScriptConfig:
    """Generates the high-converting 8-second script sequence."""
    print("✍️ [Agent: Copywriter] Drafting modular script.")
    
    # In production: Replace with LLM structured output
    return ScriptConfig(
        hook="Stop burning cash on manual ad ops.",
        problem="You're losing sleep while your campaigns bleed money.",
        solution="Deploy autonomous agent armies to optimize ROAS 24/7.",
        offer="Start your risk-free pilot today.",
        cta="Click below to scale automatically."
    )