# agents/tools/analysis/google_analysis/search_term_audit.py
"""
Google Ads Search Term Audit.

Analyzes the Search Terms Report to find:
  1. Wasted spend on irrelevant queries
  2. High-performing queries to add as keywords
  3. Negative keyword opportunities

The Search Terms Report shows the ACTUAL queries people typed into Google
that triggered your ads. This is critical because:
  - Broad match keywords can trigger on unrelated searches
  - You might be paying for clicks from people who will never convert
  - Hidden gem queries might be converting well but aren't keywords yet
"""

import logging
from typing import Any, Dict, List
from agents.state import AgentState

logger = logging.getLogger(__name__)


def analyze_search_terms(terms: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Analyze search terms to find waste, opportunities, and negative keyword suggestions.
    
    Returns:
        Structured analysis with categorized terms, waste estimates, and recommendations.
    """
    if not terms:
        return {
            "summary": "No search term data available.",
            "wasted_spend": 0,
            "issues": [],
            "recommendations": ["Enable Search campaigns to generate search term data"],
            "negative_keyword_suggestions": [],
            "keyword_opportunities": [],
        }
    
    total_spend = sum(t.get("spend", 0) for t in terms)
    total_clicks = sum(t.get("clicks", 0) for t in terms)
    total_conversions = sum(t.get("conversions", 0) for t in terms)
    
    # --- Categorize Terms ---
    # 1. WASTE: High spend, zero conversions
    waste_terms = [
        t for t in terms
        if t.get("spend", 0) > 0 and t.get("conversions", 0) == 0 and t.get("clicks", 0) >= 3
    ]
    wasted_spend = sum(t.get("spend", 0) for t in waste_terms)
    
    # 2. OPPORTUNITIES: Terms converting well that aren't added as keywords
    opportunity_terms = [
        t for t in terms
        if t.get("conversions", 0) > 0
        and t.get("status") != "ADDED"  # Not yet a keyword
    ]
    
    # 3. HIGH CPA: Converting but expensively
    high_cpa_terms = [
        t for t in terms
        if t.get("conversions", 0) > 0
        and t.get("cpa", 0) > 0
        and t.get("spend", 0) / max(t.get("conversions", 0), 0.01) > (total_spend / max(total_conversions, 1)) * 2
    ]
    
    # --- Generate Negative Keyword Suggestions ---
    # Terms with high spend, no conversions, and 5+ clicks are candidates
    negative_suggestions = []
    for t in sorted(waste_terms, key=lambda x: x.get("spend", 0), reverse=True)[:20]:
        negative_suggestions.append({
            "term": t.get("search_term", ""),
            "wasted_spend": round(t.get("spend", 0), 2),
            "clicks": t.get("clicks", 0),
            "campaign": t.get("campaign_name", ""),
            "ad_group": t.get("ad_group_name", ""),
            "reason": "High spend with zero conversions",
        })
    
    # --- Generate Keyword Opportunities ---
    keyword_opportunities = []
    for t in sorted(opportunity_terms, key=lambda x: x.get("conversions", 0), reverse=True)[:15]:
        conv = t.get("conversions", 0)
        spend = t.get("spend", 0)
        keyword_opportunities.append({
            "term": t.get("search_term", ""),
            "conversions": conv,
            "spend": round(spend, 2),
            "cpa": round(spend / conv, 2) if conv > 0 else 0,
            "clicks": t.get("clicks", 0),
            "campaign": t.get("campaign_name", ""),
            "recommendation": "Add as exact match keyword for better control and lower CPC",
        })
    
    # --- Issues ---
    issues = []
    
    waste_pct = (wasted_spend / total_spend * 100) if total_spend > 0 else 0
    if waste_pct > 30:
        issues.append({
            "issue": f"{waste_pct:.0f}% of spend goes to non-converting search terms",
            "severity": "Critical",
            "evidence": f"${wasted_spend:.2f} spent on {len(waste_terms)} terms with zero conversions",
            "impact": "Significant budget waste on irrelevant traffic",
        })
    elif waste_pct > 15:
        issues.append({
            "issue": f"{waste_pct:.0f}% of spend goes to non-converting search terms",
            "severity": "Warning",
            "evidence": f"${wasted_spend:.2f} spent on {len(waste_terms)} terms with zero conversions",
            "impact": "Moderate budget waste that could be redirected to converting terms",
        })
    
    if len(opportunity_terms) > 5:
        issues.append({
            "issue": f"{len(opportunity_terms)} converting search terms aren't added as keywords",
            "severity": "Warning",
            "evidence": "These terms convert but you have less control over when they trigger",
            "impact": "Adding them as exact match keywords can lower CPC and improve targeting",
        })
    
    # --- Recommendations ---
    recommendations = []
    
    if negative_suggestions:
        recommendations.append(
            f"Add {min(len(negative_suggestions), 10)} negative keywords to stop wasting "
            f"${wasted_spend:.2f} on irrelevant searches"
        )
    
    if keyword_opportunities:
        recommendations.append(
            f"Add {min(len(keyword_opportunities), 5)} top-converting search terms as "
            f"exact match keywords for better cost control"
        )
    
    if total_clicks > 100 and total_conversions == 0:
        recommendations.append(
            "No conversions from any search terms — check your conversion tracking setup"
        )
    
    # --- Summary ---
    if waste_pct > 30:
        summary = (
            f"⚠️ High waste detected: ${wasted_spend:.2f} ({waste_pct:.0f}%) spent on "
            f"non-converting terms. Add negative keywords immediately."
        )
    elif waste_pct > 10:
        summary = (
            f"Moderate waste: ${wasted_spend:.2f} ({waste_pct:.0f}%) on non-converting terms. "
            f"Found {len(keyword_opportunities)} keyword opportunities."
        )
    else:
        summary = (
            f"Search terms look healthy. {len(keyword_opportunities)} opportunities to "
            f"add as exact match keywords."
        )
    
    return {
        "summary": summary,
        "total_terms_analyzed": len(terms),
        "total_spend": round(total_spend, 2),
        "total_conversions": total_conversions,
        "wasted_spend": round(wasted_spend, 2),
        "waste_percentage": round(waste_pct, 1),
        "distribution": {
            "converting": len([t for t in terms if t.get("conversions", 0) > 0]),
            "non_converting": len(waste_terms),
            "low_volume": len([t for t in terms if t.get("clicks", 0) < 3]),
        },
        "issues": issues,
        "recommendations": recommendations,
        "negative_keyword_suggestions": negative_suggestions[:15],
        "keyword_opportunities": keyword_opportunities[:10],
    }


async def search_term_audit_node(state: AgentState) -> Dict[str, Any]:
    """
    LangGraph node: Fetches and analyzes Search Terms for a Google Ads account.
    Only runs when platform == "google".
    """
    platform = (state.get("platform") or "meta").lower()
    
    if platform != "google":
        logger.info("[SEARCH TERMS] Skipping — not a Google account")
        return {}
    
    ad_account_id = state.get("ad_account_id", "")
    logger.info(f"[SEARCH TERMS] Starting analysis for {ad_account_id}")
    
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
        
        terms = await adapter.get_search_terms(ad_account_id, credentials, days_back=30)
        analysis = analyze_search_terms(terms)
        
        logger.info(
            f"[SEARCH TERMS] Complete — {analysis['total_terms_analyzed']} terms, "
            f"${analysis['wasted_spend']} waste found"
        )
        return {"search_term_analysis": analysis}
        
    except Exception as e:
        logger.error(f"[SEARCH TERMS] Failed: {e}")
        return {"search_term_analysis": {"error": str(e)}}
