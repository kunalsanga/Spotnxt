from agents.state import AgentState
from typing import Dict, Any, List

# Import classifier helpers
from agents.tools.analysis.general_analysis.objective_classifier import (
    _get_target_kpis,
    _get_success_metrics,
    _get_audit_weights,
)

async def objective_aware_rules_engine(state: AgentState):
    """
    PURPOSE:
    - Emit objective-aware PERFORMANCE SIGNALS
    - DO NOT name human-readable issues here
    - Preserve raw metrics for later root-cause resolution
    """

    new_state = dict(state)

    campaigns = new_state.get("meta_ads_data", [])
    objective_analysis = new_state.get("objective_analysis")

    # ---------------------------------------------------------
    # 1. Rebuild objective analysis if missing
    # ---------------------------------------------------------
    if not objective_analysis and campaigns:
        rebuilt = []

        for campaign in campaigns:
            raw_objective = (campaign.get("objective") or "").upper()
            campaign_id = str(campaign.get("id"))
            campaign_name = campaign.get("name", "Unknown")

            objective_type = "UNKNOWN"
            if any(k in raw_objective for k in ["OUTCOME_AWARENESS", "AWARENESS", "BRAND_AWARENESS", "REACH"]):
                objective_type = "AWARENESS"
            elif any(k in raw_objective for k in ["TRAFFIC", "ENGAGEMENT", "LEAD", "APP"]):
                objective_type = "CONSIDERATION"
            elif any(k in raw_objective for k in ["CONVERSION", "PURCHASE", "SALES", "CATALOG"]):
                objective_type = "CONVERSION"

            rebuilt.append({
                "campaign_id": campaign_id,
                "campaign_name": campaign_name,
                "raw_objective": raw_objective,
                "objective_type": objective_type,
                "primary_kpi": _get_success_metrics(objective_type).get("primary", "N/A"),
                "target_kpis": _get_target_kpis(objective_type, raw_objective),
                "success_metrics": _get_success_metrics(objective_type),
                "audit_weight": _get_audit_weights(objective_type),
            })

        new_state["objective_analysis"] = rebuilt
        objective_analysis = rebuilt

    if not objective_analysis:
        new_state["objective_aware_issues"] = []
        return new_state

    # ---------------------------------------------------------
    # 2. Emit DIAGNOSTIC SIGNALS (not issues)
    # ---------------------------------------------------------
    signals = []

    for campaign in campaigns:
        campaign_id = str(campaign.get("id"))
        campaign_name = campaign.get("name", "Unknown")

        obj = next(
            (o for o in objective_analysis if o["campaign_id"] == campaign_id),
            None
        )
        if not obj:
            continue

        objective_type = obj["objective_type"]
        summaries = campaign.get("daily_summaries", [])

        # Aggregate metrics
        spend = sum(float(s.get("spend") or 0) for s in summaries)
        impressions = sum(int(s.get("impressions") or 0) for s in summaries)
        clicks = sum(int(s.get("clicks") or 0) for s in summaries)
        conversions = sum(int(s.get("conversions") or 0) for s in summaries)
        revenue = sum(float(s.get("purchase_value") or 0) for s in summaries)

        freqs = [float(s.get("frequency") or 0) for s in summaries if s.get("frequency")]
        frequency = sum(freqs) / len(freqs) if freqs else 0.0

        ctr = (clicks / impressions * 100) if impressions else 0.0
        cpm = (spend / impressions * 1000) if impressions else 0.0
        cpc = (spend / clicks) if clicks else 0.0
        cpa = (spend / conversions) if conversions else 0.0
        roas = (revenue / spend) if spend else 0.0
        conversion_rate = (conversions / clicks * 100) if clicks else 0.0

        # -------------------------------------------------
        # SIGNAL GENERATION (RAW, FACTUAL)
        # -------------------------------------------------
        if ctr < 0.8:
            signals.append({
                "campaign": campaign_name,
                "objective": objective_type,
                "signal": "LOW_CTR",
                "metrics": {
                    "ctr": round(ctr, 2),
                    "frequency": round(frequency, 2),
                    "impressions": impressions
                },
                "evidence": f"CTR {ctr:.2f}% below expected baseline",
            })

        if frequency > 3.5:
            signals.append({
                "campaign": campaign_name,
                "objective": objective_type,
                "signal": "HIGH_FREQUENCY",
                "metrics": {
                    "frequency": round(frequency, 2),
                    "ctr": round(ctr, 2)
                },
                "evidence": f"Frequency {frequency:.2f} indicates possible fatigue",
            })

        if objective_type == "CONVERSION" and ctr > 1.0 and conversion_rate < 0.8:
            signals.append({
                "campaign": campaign_name,
                "objective": objective_type,
                "signal": "LOW_CONVERSION_RATE",
                "metrics": {
                    "ctr": round(ctr, 2),
                    "conversion_rate": round(conversion_rate, 2),
                    "cpa": round(cpa, 2)
                },
                "evidence": "Clicks present but conversions not happening",
            })

        if cpm > 25:
            signals.append({
                "campaign": campaign_name,
                "objective": objective_type,
                "signal": "HIGH_CPM",
                "metrics": {
                    "cpm": round(cpm, 2),
                    "ctr": round(ctr, 2)
                },
                "evidence": f"CPM {cpm:.2f} is above efficient range",
            })

    # ---------------------------------------------------------
    # 3. Store signals (NOT issues)
    # ---------------------------------------------------------
    new_state["objective_aware_issues"] = signals
    return new_state
