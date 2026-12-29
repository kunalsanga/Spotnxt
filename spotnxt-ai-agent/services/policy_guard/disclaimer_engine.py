def get_disclaimer(intent_text: str) -> str | None:
    text = intent_text.lower()

    # Finance / Crypto disclaimers
    if "crypto" in text or "investment" in text or "returns" in text:
        return (
            "⚠️ **Disclaimer**:\n"
            "Investments are subject to market risks. "
            "Returns are not guaranteed. "
            "Please consult a qualified financial advisor."
        )

    # Ads / Performance disclaimers
    if "performance" in text or "roi" in text or "cpa" in text:
        return (
            "⚠️ **Disclaimer**:\n"
            "Ad performance depends on multiple factors including audience, "
            "budget, and market conditions. Past performance does not guarantee results."
        )

    return None
