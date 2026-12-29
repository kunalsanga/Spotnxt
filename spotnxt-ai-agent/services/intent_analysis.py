def analyze_intent(text: str) -> dict:
    text_l = text.lower()

    if any(k in text_l for k in ["crypto", "trading", "investment"]):
        domain = "finance"
        risk = "high"
    elif "loan" in text_l:
        domain = "loan"
        risk = "high"
    else:
        domain = "general"
        risk = "low"

    return {
        "raw_text": text,
        "domain": domain,
        "risk": risk
    }
