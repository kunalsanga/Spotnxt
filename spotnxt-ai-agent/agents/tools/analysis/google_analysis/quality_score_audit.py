# agents/tools/analysis/google_analysis/quality_score_audit.py
"""
Google Ads Quality Score Audit.

Analyzes keyword-level Quality Scores and generates actionable insights.
Quality Score is a 1-10 rating Google gives each keyword based on:
  1. Expected Click-Through Rate (CTR)
  2. Ad Relevance
  3. Landing Page Experience

Higher Quality Score = lower CPC + better ad positions.
This is the #1 optimization lever unique to Google Ads.
"""

import logging
from typing import Any, Dict, List
from agents.state import AgentState

logger = logging.getLogger(__name__)


# -----------------------------------------------------------
# BENCHMARKS
# -----------------------------------------------------------
QS_BENCHMARKS = {
    "excellent": 8,   # 8-10: Excellent — low CPC, great position
    "good": 6,        # 6-7:  Good — competitive
    "average": 4,     # 4-5:  Average — room to improve
    "poor": 1,        # 1-3:  Poor — high CPC, bad position
}


def analyze_quality_scores(keywords: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Analyze Quality Score distribution and find optimization opportunities.
    
    Returns:
        Structured analysis with scores, distribution, issues, and recommendations.
    """
    if not keywords:
        return {
            "summary": "No keywords found to analyze.",
            "distribution": {},
            "issues": [],
            "recommendations": ["Add keywords to your ad groups to enable Quality Score analysis"],
            "average_score": 0,
        }
    
    # --- Score Distribution ---
    excellent = [k for k in keywords if (k.get("quality_score") or 0) >= QS_BENCHMARKS["excellent"]]
    good = [k for k in keywords if QS_BENCHMARKS["good"] <= (k.get("quality_score") or 0) < QS_BENCHMARKS["excellent"]]
    average = [k for k in keywords if QS_BENCHMARKS["average"] <= (k.get("quality_score") or 0) < QS_BENCHMARKS["good"]]
    poor = [k for k in keywords if 0 < (k.get("quality_score") or 0) < QS_BENCHMARKS["average"]]
    unscored = [k for k in keywords if not k.get("quality_score")]
    
    total_scored = len(excellent) + len(good) + len(average) + len(poor)
    avg_score = 0
    if total_scored > 0:
        avg_score = sum(k.get("quality_score", 0) for k in keywords if k.get("quality_score")) / total_scored
    
    distribution = {
        "excellent_8_10": len(excellent),
        "good_6_7": len(good),
        "average_4_5": len(average),
        "poor_1_3": len(poor),
        "unscored": len(unscored),
        "total": len(keywords),
    }
    
    # --- Find Issues ---
    issues = []
    recommendations = []
    
    # Issue 1: Many poor-scoring keywords
    if len(poor) > 0:
        worst = sorted(poor, key=lambda k: k.get("quality_score", 0))[:5]
        worst_names = [k.get("keyword", "?") for k in worst]
        issues.append({
            "issue": f"{len(poor)} keywords have Quality Score below 4",
            "severity": "Critical",
            "evidence": f"Worst keywords: {', '.join(worst_names)}",
            "impact": "These keywords have significantly higher CPC and worse ad positions",
        })
        recommendations.append(
            "Rewrite ad copy for low-QS keywords to better match the search intent"
        )
    
    # Issue 2: Low expected CTR
    low_ctr_keywords = [
        k for k in keywords
        if k.get("expected_ctr") in ("BELOW_AVERAGE",)
    ]
    if low_ctr_keywords:
        issues.append({
            "issue": f"{len(low_ctr_keywords)} keywords have below-average expected CTR",
            "severity": "Warning",
            "evidence": "Google predicts these ads won't get many clicks",
            "impact": "Lower CTR prediction raises your CPC",
        })
        recommendations.append(
            "Add the keyword text directly into your ad headlines to boost expected CTR"
        )
    
    # Issue 3: Poor landing page experience
    bad_lp = [
        k for k in keywords
        if k.get("landing_page_experience") in ("BELOW_AVERAGE",)
    ]
    if bad_lp:
        issues.append({
            "issue": f"{len(bad_lp)} keywords have below-average landing page experience",
            "severity": "Warning",
            "evidence": "Google thinks your landing pages don't match what users expect",
            "impact": "Poor landing page quality increases CPC and reduces conversions",
        })
        recommendations.append(
            "Ensure landing pages load fast, are mobile-friendly, and match the ad's promise"
        )
    
    # Issue 4: Low ad relevance
    low_relevance = [
        k for k in keywords
        if k.get("creative_quality") in ("BELOW_AVERAGE",)
    ]
    if low_relevance:
        issues.append({
            "issue": f"{len(low_relevance)} keywords have below-average ad relevance",
            "severity": "Warning",
            "evidence": "Your ads don't closely match these search queries",
            "impact": "Low relevance means Google shows your ad less often",
        })
        recommendations.append(
            "Create tighter ad groups — group similar keywords together and write specific ads for each group"
        )
    
    # Positive feedback
    if len(excellent) > len(poor):
        recommendations.insert(0,
            f"Great job! {len(excellent)} keywords score 8+. Focus budget on these high-performers."
        )
    
    # --- Summary ---
    if avg_score >= 7:
        summary = f"Strong Quality Scores (avg {avg_score:.1f}/10). Your keywords are well-optimized."
    elif avg_score >= 5:
        summary = f"Average Quality Scores (avg {avg_score:.1f}/10). There's room to improve ad relevance and landing pages."
    elif avg_score > 0:
        summary = f"Low Quality Scores (avg {avg_score:.1f}/10). You're likely paying more per click than necessary."
    else:
        summary = "No Quality Score data available yet. Keywords need more impressions."
    
    return {
        "summary": summary,
        "average_score": round(avg_score, 1),
        "distribution": distribution,
        "issues": issues,
        "recommendations": recommendations,
        "top_keywords": [
            {
                "keyword": k.get("keyword"),
                "score": k.get("quality_score"),
                "campaign": k.get("campaign_name"),
                "ad_group": k.get("ad_group_name"),
            }
            for k in sorted(keywords, key=lambda x: x.get("quality_score", 0), reverse=True)[:10]
        ],
        "bottom_keywords": [
            {
                "keyword": k.get("keyword"),
                "score": k.get("quality_score"),
                "expected_ctr": k.get("expected_ctr"),
                "ad_relevance": k.get("creative_quality"),
                "landing_page": k.get("landing_page_experience"),
                "campaign": k.get("campaign_name"),
            }
            for k in sorted(keywords, key=lambda x: x.get("quality_score", 0))[:10]
            if k.get("quality_score", 0) > 0
        ],
    }


async def quality_score_audit_node(state: AgentState) -> Dict[str, Any]:
    """
    LangGraph node: Fetches and analyzes Quality Scores for a Google Ads account.
    Only runs when platform == "google".
    """
    platform = (state.get("platform") or "meta").lower()
    
    if platform != "google":
        logger.info("[QS AUDIT] Skipping — not a Google account")
        return {}
    
    ad_account_id = state.get("ad_account_id", "")
    logger.info(f"[QS AUDIT] Starting Quality Score analysis for {ad_account_id}")
    
    try:
        from services.platforms.google.adapter import GoogleAdapter
        from db.session import AsyncSessionLocal
        from sqlalchemy import select
        from models.google.google_ad_account import GoogleAdAccount
        
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(GoogleAdAccount).where(
                    GoogleAdAccount.google_customer_id == ad_account_id,
                )
            )
            account = result.scalar_one_or_none()
        
        if not account or not account.oauth_refresh_token:
            return {}
        
        adapter = GoogleAdapter()
        credentials = {
            "refresh_token": account.oauth_refresh_token,
            "customer_id": account.google_customer_id,
        }
        
        keywords = await adapter.get_quality_scores(ad_account_id, credentials)
        analysis = analyze_quality_scores(keywords)
        
        logger.info(f"[QS AUDIT] Complete — avg score: {analysis['average_score']}")
        return {"quality_score_analysis": analysis}
        
    except Exception as e:
        logger.error(f"[QS AUDIT] Failed: {e}")
        return {"quality_score_analysis": {"error": str(e)}}
