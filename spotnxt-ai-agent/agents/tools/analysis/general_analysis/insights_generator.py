import logging
import re
from typing import Dict, Any, List
from collections import defaultdict
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger
from utils.currency import get_currency_symbol

from pydantic import BaseModel
from services.llm_api import call_llm_with_structured_output

# Import audit logger safely - handles cases where the module might be missing in local tests
try:
    from utils.audit_logger import get_audit_logger
except ImportError:
    def get_audit_logger(): return None

# Import signal aggregator for structured LLM context
try:
    from agents.tools.analysis.signals.signal_aggregator import SignalAggregator
    HAS_SIGNAL_AGGREGATOR = True
except ImportError:
    HAS_SIGNAL_AGGREGATOR = False
    logger.warning("⚠️ SignalAggregator not available, skipping signal aggregation")

logger = logging.getLogger(__name__)

# --- PYDANTIC SCHEMA FOR NATIVE AI UI CARDS ---
class SpotlightCardContent(BaseModel):
    issue_simple: str
    why_text: str
    recommendation_title: str
    recommendation_simple: str
    why_simple: str
    how_simple: str
# --- HELPER: SAFE MATH ---
def _safe_div(n, d): 
    return n / d if d and d > 0 else 0.0

# --- HELPER: ISSUE REFINER ---
def _refine_issue_definitions(issues: List[Dict]) -> List[Dict]:
    """
    Intercepts generic issues and renames them to specific, user-friendly diagnoses
    based on the actual data context (zero-data, low-data, real performance).
    """
    refined_issues = []
    
    for item in issues:
        new_item = item.copy()
        
        title = new_item.get("issue", "").lower()
        evidence = str(new_item.get("evidence", ""))
        
        # Extract number from evidence
        number_match = re.search(r"(\d+\.\d+)", evidence)
        val = float(number_match.group(1)) if number_match else None
        
        # Check for zero-data indicators in evidence
        is_zero_data = ("impressions is 0" in evidence.lower() 
                       or "spend is 0" in evidence.lower() 
                       or "not started delivering" in evidence.lower())

        # --- LOGIC 1: ZERO-DATA ISSUES (already handled by rules_engine guard) ---
        if "not delivering" in title or is_zero_data:
            # Keep as-is — already specific from rules_engine
            pass
        
        # --- LOGIC 2: CTR / CLICK RATE REFINEMENT ---
        elif "click rate" in title or "ctr" in title or "hook" in title:
            if val is not None:
                if val < 0.2:
                    new_item["issue"] = "Ad Not Getting Clicks — Creative Needs Work"
                    new_item["severity"] = "Critical"
                    new_item["why"] = "Your ad was shown to people, but almost nobody clicked. The creative doesn't stand out in the feed."
                    new_item["fix"] = "Change your visual: use a real photo instead of stock images, add a bold headline, or try a short video."
                elif val < 0.6:
                    new_item["issue"] = "Very Few Clicks — Ad Blends Into the Feed"
                    new_item["severity"] = "Critical"
                    new_item["why"] = "People see your ad but it doesn't catch their eye enough to click."
                    new_item["fix"] = "Try a completely different image or video. Start with a surprising fact or question to stop the scroll."
                elif val < 1.0:
                    new_item["issue"] = "Click Rate Below Average — Room to Improve"
                    new_item["severity"] = "Warning"
                    new_item["why"] = "Your click rate is below the typical range. The ad works but isn't compelling enough."
                    new_item["fix"] = "Test 2-3 different headlines or opening images. Small changes can significantly boost clicks."

        # --- LOGIC 3: LANDING PAGE REFINEMENT ---
        elif "landing" in title or "conversion" in title:
            if val is not None and val < 1.0: 
                new_item["issue"] = "People Click But Don't Convert — Website May Not Match Ad"
                new_item["why"] = "Users click your ad but leave the website without taking action. The ad and landing page may feel disconnected."
                new_item["fix"] = "Make sure your website headline matches your ad, and the page loads quickly on mobile."

        # --- LOGIC 4: COST ISSUES ---
        elif "cost" in title or "cpa" in title or "cpc" in title:
            # Keep the already-specific names from rules_engine
            pass
            
        # --- LOGIC 5: FREQUENCY / FATIGUE ---
        elif "frequency" in title or "fatigue" in title or "same people" in title:
            # Keep the already-specific names from rules_engine
            pass

        refined_issues.append(new_item)
        
    return refined_issues

# --- 1. GRANULAR METRIC CALCULATION (Merged Logic) ---
def calculate_granular_metrics(campaign: Dict, objective_type: str, currency_symbol: str = "$") -> Dict[str, Any]:
    summaries = campaign.get("daily_summaries", [])
    
    spend = sum(float(s.get("spend") or 0) for s in summaries)
    imps = sum(int(s.get("impressions") or 0) for s in summaries)
    clicks = sum(int(s.get("clicks") or 0) for s in summaries)
    results = sum(float(s.get("conversions") or s.get("results") or 0) for s in summaries)
    value = sum(float(s.get("purchase_value") or 0) for s in summaries)
    
    freqs = [float(s.get("frequency") or 0) for s in summaries if s.get("frequency")]
    frequency = sum(freqs) / len(freqs) if freqs else 1.0
    
    # ---- FALLBACK: aggregate from ad sets if campaign has no data ----
    if (spend == 0 or imps == 0) and campaign.get("ad_sets"):

        for adset in campaign["ad_sets"]:
            for day in adset.get("daily_summaries", []):

                spend += float(day.get("spend", 0))
                imps += int(day.get("impressions", 0))
                clicks += int(day.get("clicks", 0))
                results += float(
                    day.get("results")
                    or day.get("conversions")
                    or 0
                )
    
    c_name = campaign.get("name") or campaign.get("campaignName") or "Unknown"


    metrics = {
        "campaign_name": c_name,
        "objective": objective_type,
        "spend": f"{currency_symbol}{spend:.2f}",
        "frequency": f"{frequency:.2f}",
        "impressions": imps,
    }
    
    # Always calculate these metrics if data exists
    cpm = _safe_div(spend, imps) * 1000
    ctr = _safe_div(clicks, imps) * 100
    cpc = _safe_div(spend, clicks)
    cpa = _safe_div(spend, results) 
    
    # APP INSTALL OBJECTIVE SUPPORT
    if campaign.get("objective") == "APP_INSTALLS":
        primary_label = "CPI"
        primary_value = f"{currency_symbol}{cpa:.2f}" 
    roas = _safe_div(value, spend)

    # Add all metrics to the response (for data tables/exports)
    metrics.update({
        "cpm": f"{currency_symbol}{cpm:.2f}",
        "ctr": f"{ctr:.2f}%",
        "cpc": f"{currency_symbol}{cpc:.2f}",
        "cpa": f"{currency_symbol}{cpa:.2f}" if results > 0 else f"{currency_symbol}0.00",
        "roas": f"{roas:.2f}x" if value > 0 else "0.00x",
        "conversions": int(results),
        "primary_value": f"{currency_symbol}{cpm:.2f}", # Default fallback
        "primary_label": "CPM"
    })

    # Set PRIMARY display metric based on objective type
    if objective_type == "AWARENESS":
        metrics.update({
            "primary_label": "CPM", "primary_value": f"{currency_symbol}{cpm:.2f}",
        })
    elif objective_type == "CONSIDERATION":
        metrics.update({
            "primary_label": "CTR", "primary_value": f"{ctr:.2f}%",
            "secondary_label": "CPC", "secondary_value": f"{currency_symbol}{cpc:.2f}",
        })
    elif objective_type == "CONVERSION":
        is_leads = "lead" in campaign.get("objective", "").lower()
        if is_leads:
            metrics.update({
                "primary_label": "CPL", "primary_value": f"{currency_symbol}{cpa:.2f}",
                "secondary_label": "Leads", "secondary_value": int(results)
            })
        else:
            metrics.update({
                "primary_label": "ROAS", "primary_value": f"{roas:.2f}x",
                "secondary_label": "CPA", "secondary_value": f"{currency_symbol}{cpa:.2f}"
            })
            
    return metrics

# --- 2. CREATIVE ANALYSIS (Merged Logic) ---
def _analyze_creatives_section(creatives: List[Dict]) -> Dict[str, Any]:
    if not creatives:
        # Fallback for empty creative list
        return { 
            "summary": "No ad-level data available.", 
            "summary_simple": "We couldn't find any ads to analyze.",
            "details": [{
                "ad_name": "Test Creative (Auto-Generated)",
                "ctr": 0.5,
                "audit": {"issue": "Data Missing", "what_to_change": "Check input source"}
            }], 
            "count": 0 
        }

    analyzed = []
    issues_found = 0
    
    # Filter out mock/test ads (From Friend's Logic)
    valid_creatives = [
        c for c in creatives 
        if "mock" not in str(c.get("ad_id", "")).lower() 
        and "test_creative" not in str(c.get("ad_name", "")).lower()
    ]
    # Fallback if filtering removes everything
    if not valid_creatives and creatives:
        valid_creatives = creatives

    for c in valid_creatives:
        audit = c.get("audit", {}) or {}
        ctr = float(c.get("ctr") or 0) if "ctr" in c else 0.0
        
        status = "Healthy"
        feedback = "Good performance."
        feedback_simple = "This ad is doing well!"
        
        # New: Dedicated Landing Page Feedback
        lp_feedback = "No landing page URL found to analyze."
        
        # Priority: LP Issue -> Audit Issue -> Critical Math -> Warning Math
        
        lp_audit = c.get("landing_page_audit", {})
        if lp_audit:
            if "error" in lp_audit:
                 # Surface error as a note in the specific field
                 lp_feedback = f"Landing Page check skipped. {lp_audit['error']}"
            elif not lp_audit.get("is_consistent", True):
                status = "Critical Fix Needed"
                # Detailed analytical feedback for mismatch
                issue = lp_audit.get('issue', 'Content mismatch detected')
                evidence = lp_audit.get('evidence', 'No specific evidence provided.')
                fix = lp_audit.get('recommendation', 'Check landing page content.')
                
                lp_feedback = f"Mismatch: {issue}. Reasoning: {evidence}. Fix: {fix}"
                
                # If LP issue is the ONLY issue, update main feedback too so it's not ignored in summary views
                feedback = "**Landing Page Mismatch:** Content on page doesn't match ad claims."
                feedback_simple = "Your ad promises something that isn't clear on your website."
                issues_found += 1
            else:
                # Analytical feedback for success
                evidence = lp_audit.get('evidence')
                if not evidence or evidence == "N/A":
                    evidence = "Ad claims are verified on the landing page."
                lp_feedback = f"Match: Landing page validates ad claims. Reasoning: {evidence}"
            
        # Check video-specific audit issues FIRST (they are more specific)
        video_issue = audit.get("video_issue")
        pacing_issue = audit.get("pacing_issue")
        
        if video_issue:
            if status != "Critical Fix Needed":
                status = "Needs Attention"
            video_fix = audit.get("video_fix", "Improve the first 3 seconds.")
            feedback = f"**{video_issue}**: {video_fix}"
            feedback_simple = f"{video_issue}. {video_fix}"
            issues_found += 1
        elif pacing_issue:
            if status != "Critical Fix Needed":
                status = "Needs Attention"
            pacing_fix = audit.get("pacing_fix", "Speed up the editing.")
            feedback = f"**{pacing_issue}**: {pacing_fix}"
            feedback_simple = f"{pacing_issue}. {pacing_fix}"
            issues_found += 1
        # Check other audit issues (Visuals, Copy, etc.)
        elif audit and "issue" in audit:
            # If we already have a Critical LP issue, don't downgrade status to "Needs Attention"
            if status != "Critical Fix Needed":
                status = "Needs Attention"
                
            specific_tag = audit.get("tags", ["visuals"])[0] if audit.get("tags") else "creative"
            feedback = f"**{audit['issue']}**: Detected '{specific_tag}' issues. {audit.get('what_to_change')}"
            
            # Use the actual AI-generated advice instead of generic templates
            what_to_change = audit.get('what_to_change', '').strip()
            issue_title = audit.get('issue', '').strip()
            
            if what_to_change and issue_title:
                # Add a period if missing to separate sentences clearly
                separator = ". " if not issue_title.endswith(('.', '!', '?')) else " "
                feedback_simple = f"{issue_title}{separator}{what_to_change}"
            elif what_to_change:
                feedback_simple = what_to_change
            elif issue_title:
                feedback_simple = issue_title
            else:
                feedback_simple = "This ad needs some adjustments. Try a different approach."
            issues_found += 1
            
        elif ctr < 0.2:
              if status != "Critical Fix Needed":
                status = "Critical"
              # Check if it's zero impressions (not delivered) vs. actually seen but not clicked
              impressions_val = c.get("impressions", 0)
              try:
                  impressions_val = int(impressions_val)
              except (ValueError, TypeError):
                  impressions_val = 0
              if impressions_val == 0:
                  feedback = "**Ad Not Delivered Yet:** This ad hasn't been shown to anyone. Check if the campaign is active and the budget is set."
                  feedback_simple = "This ad hasn't been shown to anyone yet. Make sure the campaign is turned on and has a budget."
              else:
                  feedback = "**Ad Not Getting Clicks:** Your ad was shown to people, but almost nobody clicked. The creative needs to stand out more."
                  feedback_simple = "People are seeing your ad but not clicking. Try a different image, headline, or video to grab their attention."
              issues_found += 1
        elif ctr < 0.8:
            if status != "Critical Fix Needed":
                status = "Needs Attention"
            feedback = "**Low Click Rate:** People see your ad but don't click. Try a more eye-catching opening."
            feedback_simple = "Your ad is getting views but not enough clicks. Try a different headline or a more striking image."
            issues_found += 1
        
        # Build the output entry
        entry = {
            "id": c.get("ad_id", "Unknown"),
            "name": c.get("ad_name", "Unknown"),
            "ctr": f"{ctr:.2f}%",
            "status": status,
            "audit_feedback": feedback,
            "audit_feedback_simple": feedback_simple,
            "landing_page_feedback": lp_feedback,
            "landing_page_url": c.get("website_url")
        }
        
        # Determine actual asset type from creative data
        is_video = bool(c.get("video_url") or c.get("video_id"))
        entry["asset_type"] = "VIDEO" if is_video else "IMAGE"
        
        # Add visual analysis fields if present
        visual_audit = c.get("visual_audit") or {}
        if visual_audit:
            entry["visual_score"] = visual_audit.get("visual_score")
            if is_video:
                entry["hook_rating"] = visual_audit.get("hook_rating")
                entry["pacing_rating"] = visual_audit.get("pacing_rating")
        else:
            ai_score = c.get("ai_visual_score")
            if ai_score is not None:
                entry["visual_score"] = ai_score
        
        # Add deep video analysis fields (only for videos)
        if is_video:
            if c.get("ai_hook_rating"):
                entry["hook_rating"] = c.get("ai_hook_rating")
            if c.get("ai_pacing_rating"):
                entry["pacing_rating"] = c.get("ai_pacing_rating")
            if c.get("frame_by_frame"):
                entry["frame_by_frame"] = c.get("frame_by_frame")
            if c.get("brand_reveal"):
                entry["brand_reveal"] = c.get("brand_reveal")
            if c.get("storytelling_arc"):
                entry["storytelling_arc"] = c.get("storytelling_arc")
            if c.get("specific_issues"):
                entry["specific_issues"] = c.get("specific_issues")
            if c.get("text_overlays_detected"):
                entry["text_overlays_detected"] = c.get("text_overlays_detected")
            if c.get("framework_alignment"):
                entry["framework_alignment"] = c.get("framework_alignment")
        
        analyzed.append(entry)

    ads_with_issues = len([a for a in analyzed if a.get("status") in ["Critical Fix Needed", "Needs Attention", "Critical"]])
    
    summary = f"Found {issues_found} creative issues." if issues_found else "All creatives healthy."
    if ads_with_issues > 0:
        summary_simple = f"We found {ads_with_issues} ad{'s' if ads_with_issues != 1 else ''} that need{'s' if ads_with_issues == 1 else ''} your attention."
    else:
        summary_simple = "All your ads are performing well!"
        
    return {"summary": summary, "summary_simple": summary_simple, "details": analyzed, "count": len(analyzed)}

# --- 3. GRAPH & CONTEXT HELPERS (From Your Logic + Friend's Refinements) ---

def _generate_comprehensive_trend_data(campaigns: List[Dict], metric: str = "CTR") -> List[Dict]:
    """
    Generates a Unified List of data points, sorted by date.
    Handles 'date' (sorting) vs 'display_date' (UI).
    """
    daily_agg = defaultdict(lambda: {
        "spend": 0.0, "impressions": 0, "clicks": 0, "results": 0, "value": 0.0
    })
    
    has_data = False
    for camp in campaigns:
        for day in camp.get("daily_summaries", []):
            d_date = day.get("date_start", day.get("date", "Unknown"))
            if d_date == "Unknown": continue
            has_data = True
            
            daily_agg[d_date]["spend"] += float(day.get("spend") or 0)
            daily_agg[d_date]["impressions"] += int(day.get("impressions") or 0)
            daily_agg[d_date]["clicks"] += int(day.get("clicks") or 0)
            daily_agg[d_date]["results"] += float(day.get("conversions") or day.get("results") or 0)
            daily_agg[d_date]["value"] += float(day.get("purchase_value") or 0)

    unified_data = []
    
    # Sort by YYYY-MM-DD string to ensure correct order
    for date in sorted(daily_agg.keys()):
        data = daily_agg[date]
        
        # Calculate base metrics
        spend = data["spend"]
        imps = data["impressions"]
        clicks = data["clicks"]
        results = data["results"]
        val = data["value"]

        ctr = (clicks / imps * 100) if imps > 0 else 0.0
        cpc = (spend / clicks) if clicks > 0 else 0.0
        cpm = (spend / imps * 1000) if imps > 0 else 0.0
        cpa = (spend / results) if results > 0 else 0.0
        roas = (val / spend) if spend > 0 else 0.0
        
        # Determine value based on requested metric (for sparklines)
        if metric == "CTR": value_to_plot = ctr
        elif metric == "CPA": value_to_plot = cpa
        elif metric == "ROAS": value_to_plot = roas
        else: value_to_plot = ctr

        # Create Unified Object
        unified_data.append({
            "date": date,  # YYYY-MM-DD for sorting
            "display_date": date[5:].replace("-", "/") if len(date) >= 10 else date, # MM/DD for Chart X-Axis
            "value": round(value_to_plot, 2),
            "CTR": round(ctr, 2),
            "CPC": round(cpc, 2),
            "CPM": round(cpm, 2),
            "CPA": round(cpa, 2),
            "ROAS": round(roas, 2),
            "ENGAGEMENT": round(ctr, 2)
        })

    return unified_data if has_data else [{"date": "No Data", "display_date": "-", "value": 0}]

# =========================================================
# 🆕 AD SET DAY-WISE TREND BUILDER (ADD ONLY)
# =========================================================
def _generate_adset_daily_trends(campaigns: List[Dict]) -> List[Dict[str, Any]]:
    """
    Extracts day-wise performance for each Ad Set.
    """
    adset_trends = []

    for campaign in campaigns:
        for adset in campaign.get("ad_sets", []):
            daily = adset.get("daily_summaries", [])
            if not daily:
                continue

            trend = []
            for d in daily:
                trend.append({
                    "date": d.get("date_start"),
                    "spend": float(d.get("spend") or 0),
                    "impressions": int(d.get("impressions") or 0),
                    "clicks": int(d.get("clicks") or 0),
                    "ctr": float(d.get("ctr") or 0),
                    "cpc": float(d.get("cpc") or 0),
                    "cpm": float(d.get("cpm") or 0),
                    "conversions": int(d.get("conversions") or 0),
                    "frequency": float(d.get("frequency") or 0),
                })

            adset_trends.append({
                "campaign_id": campaign.get("id"),
                "campaign_name": campaign.get("name"),
                "ad_set_id": adset.get("id"),
                "ad_set_name": adset.get("name"),
                "daily_trend": trend
            })

    return adset_trends

# =========================================================
# 🆕 AD DAILY TREND BUILDER (ADD ONLY)
# =========================================================
def _generate_ad_daily_trends(campaigns: List[Dict]) -> List[Dict[str, Any]]:
    """
    Extracts day-wise performance for each Ad.
    """
    ad_trends = []

    for campaign in campaigns:
        for adset in campaign.get("ad_sets", []):
            for ad in adset.get("ads", []):
                daily = ad.get("daily_summaries", [])
                if not daily:
                    continue

                trend = []
                for d in daily:
                    trend.append({
                        "date": d.get("date_start"),
                        "spend": float(d.get("spend") or 0),
                        "impressions": int(d.get("impressions") or 0),
                        "clicks": int(d.get("clicks") or 0),
                        "ctr": float(d.get("ctr") or 0),
                        "cpc": float(d.get("cpc") or 0),
                        "cpm": float(d.get("cpm") or 0),
                        "conversions": int(d.get("conversions") or 0),
                        "frequency": float(d.get("frequency") or 0),
                    })

                ad_trends.append({
                    "campaign_id": campaign.get("id"),
                    "campaign_name": campaign.get("name"),
                    "ad_set_id": adset.get("id"),
                    "ad_set_name": adset.get("name"),
                    "ad_id": ad.get("id"),
                    "ad_name": ad.get("name"),
                    "daily_trend": trend
                })

    return ad_trends

# =========================================================
# 🆕 AUDIENCE DEMOGRAPHICS EXTRACTOR
# =========================================================
def _extract_audience_demographics(campaigns: List[Dict]) -> Dict[str, Any]:
    """
    Walks the campaign → adset → ad hierarchy and collects the
    audience_demographics block attached to each entity.

    Output shape:
    {
      "campaign_level": [
        { "campaign_id": str, "campaign_name": str, "demographics": { "age": [...], "gender": [...], "location": [...], "device": [...], "platform": [...] } }
      ],
      "adset_level": [
        { "adset_id": str, "adset_name": str, "campaign_id": str, "campaign_name": str, "demographics": { ... } }
      ],
      "ad_level": [
        { "ad_id": str, "ad_name": str, "adset_id": str, "adset_name": str, "campaign_id": str, "campaign_name": str, "demographics": { ... } }
      ]
    }
    """
    def _normalise(demo: dict) -> dict:
        """Map raw breakdown keys to user-friendly field names."""
        return {
            "age":      demo.get("age", []),
            "gender":   demo.get("gender", []),
            "location": demo.get("country", []),           # Meta returns 'country' (e.g. IN, US)
            "state":    demo.get("region", []),            # Meta returns 'region' (e.g. Kerala, Tamil Nadu)
            "device":   demo.get("device_platform", []),  # Meta returns 'device_platform'
            "platform": demo.get("publisher_platform", []),  # Meta returns 'publisher_platform'
        }

    campaign_level = []
    adset_level = []
    ad_level = []

    for campaign in campaigns:
        # Both internal 'id' and 'fb_campaign_id' might be present.
        # We use whatever was used as the key for demographic attachment in meta_ads_audit.py
        # which is now prioritized as the Meta ID.
        c_id   = str(campaign.get("fb_campaign_id") or campaign.get("id", ""))
        c_name = campaign.get("name", "Unknown Campaign")
        
        campaign_level.append({
            "campaign_id":   c_id,
            "campaign_name": c_name,
            "demographics":  _normalise(campaign.get("audience_demographics", {})),
        })

        for adset in campaign.get("ad_sets", []):
            s_id   = str(adset.get("id", ""))
            s_name = adset.get("name", "Unknown")

            adset_level.append({
                "adset_id":      s_id,
                "adset_name":    s_name,
                "campaign_id":   c_id,
                "campaign_name": c_name,
                "demographics":  _normalise(adset.get("audience_demographics", {})),
            })

            for ad in adset.get("ads", []):
                a_id   = str(ad.get("id", ""))
                a_name = ad.get("name", "Unknown")

                ad_level.append({
                    "ad_id":         a_id,
                    "ad_name":       a_name,
                    "adset_id":      s_id,
                    "adset_name":    s_name,
                    "campaign_id":   c_id,
                    "campaign_name": c_name,
                    "demographics":  _normalise(ad.get("audience_demographics", {})),
                })

    return {
        "campaign_level": campaign_level,
        "adset_level":    adset_level,
        "ad_level":       ad_level,
    }


def _get_context_engine(issue_title: str, evidence: str = "", currency_symbol: str = "$") -> Dict[str, str]:
    """
    Generates educational context for each issue type.
    All explanations are written in plain, conversational English.
    """
    issue_lower = issue_title.lower()
    
    # --- NOT DELIVERING (zero data) ---
    if "not delivering" in issue_lower or "no impressions" in issue_lower:
        return {
            "why": "Your campaign has zero impressions and zero spend. It hasn't started showing ads yet — this is a setup issue, not a creative problem.",
            "how": "Check these things: (1) Is the campaign switched ON? (2) Is a daily budget set? (3) Is the ad pending Meta review? (4) Is the payment method valid?",
            "why_simple": "Your ads haven't been shown to anyone yet. Something in the setup is preventing them from running.",
            "how_simple": "Make sure your campaign is turned on, has a budget, and your payment method is working. Meta also reviews new ads, which can take up to 24 hours."
        }
    
    # --- NOT ENOUGH DATA ---
    elif "not enough data" in issue_lower or "too few" in issue_lower:
        return {
            "why": "Your campaign has very few impressions so far. Performance metrics aren't meaningful until you have at least a few hundred views.",
            "how": "Let the campaign run for 2-3 more days. If performance doesn't improve after 500+ impressions, then review the creative.",
            "why_simple": "Your ad hasn't been shown enough times to know if it's working. Give it a couple more days.",
            "how_simple": "Wait 2-3 days for more data. If things don't improve after that, try changing the image or headline."
        }
    
    # --- NO CLICKS / LOW CLICKS ---
    elif "not getting clicks" in issue_lower or "no clicks" in issue_lower:
        return {
            "why": "Your ad was shown to people, but almost nobody clicked on it. The ad creative doesn't stand out enough in the feed.",
            "how": "Try these: (1) Use a real photo instead of stock imagery, (2) Add a bold headline with a clear benefit, (3) Test a video format.",
            "why_simple": "People are seeing your ad but scrolling past it. It isn't catching their attention.",
            "how_simple": "Try using a real photo, a bold headline that mentions a benefit, or a short video to grab attention."
        }
    
    elif "few clicks" in issue_lower or "blends into" in issue_lower:
        return {
            "why": "Your ad gets some views but very few clicks. Users see it but it doesn't compel them to act.",
            "how": "Try a completely different visual approach. Start with a question or surprising fact. Test 3 different versions.",
            "why_simple": "Your ad is getting some attention but not enough clicks. It needs to stand out more.",
            "how_simple": "Try a different image or start your ad with a question that makes people curious."
        }
    
    elif "click rate" in issue_lower or "low click" in issue_lower:
        return {
            "why": "Your click rate is below the typical range. People notice the ad but don't feel compelled to click.",
            "how": "Test 2-3 different headlines or opening images. Focus on a clear benefit that matters to your audience.",
            "why_simple": "People see your ad but don't click it enough. Something about the first impression isn't working.",
            "how_simple": "Try changing your headline or image. Start with something that makes people curious or excited."
        }
    
    # --- LANDING PAGE / CONVERSION ---
    elif "convert" in issue_lower or "mismatch" in issue_lower or "website" in issue_lower:
        return {
            "why": "People click your ad but leave the website without buying or signing up. The ad and landing page may not align.",
            "how": "Make sure your website headline matches your ad, the page loads fast on mobile, and the next step is obvious.",
            "why_simple": "People click your ad but don't take action on your website. The website might not match what the ad promised.",
            "how_simple": "Make sure your website looks like what your ad promised, loads quickly, and has a clear button to take action."
        }
    
    # --- BUDGET ---
    elif "budget" in issue_lower:
        return {
            "why": "A low or fragmented budget prevents the ad system from gathering enough data to optimize properly.",
            "how": "Consolidate budget into fewer campaigns so each one can gather enough data to perform well.",
            "why_simple": "Your budget is too spread out, so the system can't learn what works best.",
            "how_simple": "Put more budget into fewer campaigns so each one can gather enough data to improve."
        }
    
    # --- FREQUENCY / FATIGUE ---
    elif "same people" in issue_lower or "frequency" in issue_lower or "fatigue" in issue_lower or "too often" in issue_lower:
        return {
            "why": "The same people keep seeing your ad repeatedly. This causes 'ad fatigue' where they start ignoring it.",
            "how": "Create 2-3 new versions of your ad, or expand your target audience to reach fresh people.",
            "why_simple": "The same people keep seeing your ad over and over, and they're getting tired of it.",
            "how_simple": "Show your ad to new people, or create fresh versions so it doesn't feel repetitive."
        }
    
    # --- COST / CPA ---
    elif "cost" in issue_lower or "cpa" in issue_lower or "expensive" in issue_lower:
        return {
            "why": "Your cost to acquire each customer is higher than it should be. Some ads or audiences may be wasting budget.",
            "how": "Pause ads that aren't performing, focus budget on your best-performing audiences and creatives.",
            "why_simple": "You're spending too much money to get each customer.",
            "how_simple": "Stop the ads that aren't working and put that money into the ones bringing results."
        }
    
    # --- ROAS ---
    elif "return" in issue_lower or "roas" in issue_lower or "sales" in issue_lower:
        return {
            "why": "Your ad spend isn't generating enough revenue to be profitable. The return on ad spend is below target.",
            "how": "Review your landing page, pricing, and offer. Make sure the ad targets people ready to buy.",
            "why_simple": "Your ads aren't making enough money compared to what you're spending.",
            "how_simple": "Check that your website and offer match what the ad promises. Target people who are more likely to buy."
        }

    # --- FALLBACK ---
    return {
        "why": f"We found a performance issue: '{issue_title}'. This may be affecting your ad results.",
        "how": "Try creating 2-3 different versions of your ad (different image, headline, or audience) and see which performs better.",
        "why_simple": f"We found something that may be holding back your ad performance.",
        "how_simple": "Try testing a few different versions of your ad to see which one gets better results."
    }

def _extract_metric_series(unified_data: List[Dict], metric_key: str) -> List[Dict]:
    """Helper to extract specific metric list for sparklines."""
    series = []
    for item in unified_data:
        series.append({
            "date": item["date"],
            "display_date": item.get("display_date", item["date"]),
            "value": item.get(metric_key, 0.0)
        })
    return series

# --- ROOT CAUSE RESOLVER ---
def resolve_root_cause(
    signal: Dict[str, Any],
    campaign_metrics: Dict[str, Any],
    trend_data: List[Dict[str, Any]],
    objective_type: str,
    currency_symbol: str = "$"
) -> Dict[str, Any]:
    """
    Converts low-level signals into human, causal diagnoses.
    Uses data-aware branching to distinguish between zero-data, low-data,
    and real performance issues.
    """

    sig = signal.get("signal")
    m = signal.get("metrics", {})

    ctr = m.get("ctr", 0)
    freq = m.get("frequency", 0)
    cpm = m.get("cpm", campaign_metrics.get("cpm", 0))
    conv_rate = campaign_metrics.get("conversion_rate", 0)
    
    # Extract impressions if available
    impressions = 0
    try:
        impressions = int(str(campaign_metrics.get("impressions", 0)).replace(",", ""))
    except (ValueError, TypeError):
        impressions = 0
    
    # Extract spend if available
    spend_val = 0
    try:
        spend_str = str(campaign_metrics.get("spend", "0"))
        spend_val = float(re.sub(r'[^\d.]', '', spend_str) or 0)
    except (ValueError, TypeError):
        spend_val = 0

    # --- TREND DIRECTION ---
    ctr_trend = 0
    if len(trend_data) >= 2:
        ctr_trend = trend_data[-1]["CTR"] - trend_data[-2]["CTR"]

    # ------------------------------------------------
    # ROOT CAUSE DECISION TREE (data-aware)
    # ------------------------------------------------

    # 0. ZERO DATA — Campaign not delivering
    if sig == "LOW_CTR" and impressions == 0 and spend_val == 0:
        return {
            "issue": "Campaign Not Delivering — No Impressions Yet",
            "severity": "Critical",
            "why": "Your campaign hasn't shown any ads yet. This is usually a setup or billing issue, not a creative problem.",
            "fix": "Check: (1) Is the campaign turned ON? (2) Is the daily budget set? (3) Is the ad pending Meta review? (4) Is the payment method valid?"
        }

    # 1. LOW CTR with real data — Ad not getting clicks
    if sig == "LOW_CTR" and ctr < 0.2 and impressions > 0:
        return {
            "issue": "Ad Not Getting Clicks — Creative Needs Work",
            "severity": "Critical",
            "why": "Your ad was shown to people, but almost nobody clicked. The creative doesn't stand out in the feed.",
            "fix": "Change your visual: use a real photo instead of stock images, add a bold headline, or try a short video."
        }

    # 2. Creative Fatigue — frequency + declining CTR
    if sig == "LOW_CTR" and freq >= 3.5 and ctr_trend < 0:
        return {
            "issue": "Same People Seeing Your Ad Too Often — Time to Refresh",
            "severity": "Warning",
            "why": f"Your ad has been shown to the same people about {freq:.1f} times each, and clicks are declining. They're getting tired of it.",
            "fix": "Create 2-3 new versions of your ad, or expand your audience to reach fresh people."
        }

    # 3. Weak Initial Hook — low freq means fresh audience, just not clicking
    if sig == "LOW_CTR" and freq < 2:
        return {
            "issue": "Low Click Rate — Ad Not Grabbing Attention",
            "severity": "Warning",
            "why": "People are seeing your ad for the first time but scrolling past it. The opening isn't compelling enough.",
            "fix": "Change the first thing people see: try a bold question, a surprising image, or a moving video opening."
        }

    # 4. Landing Page Mismatch
    if sig == "LOW_CONVERSION_RATE" and ctr > 1.0:
        return {
            "issue": "People Click But Don't Convert — Website May Not Match Ad",
            "severity": "Critical" if objective_type == "CONVERSION" else "Warning",
            "why": "Users click your ad but leave the website without taking action. The ad and landing page may feel disconnected.",
            "fix": "Make sure your website headline matches your ad, the page loads fast on mobile, and the next step (button/form) is obvious."
        }

    # 5. Audience Cost Pressure
    if sig == "HIGH_CPM":
        formatted_cpm = f"{currency_symbol}{cpm:.2f}"
        return {
            "issue": "High Cost to Show Ad — Audience May Be Too Narrow",
            "severity": "Warning",
            "why": f"It's costing {formatted_cpm} per 1,000 views. This usually means your audience is too small or very competitive.",
            "fix": "Try broadening your target audience, remove unnecessary exclusions, or test Advantage+ placements."
        }

    # Fallback
    return {
        "issue": "Performance Below Expected Range",
        "severity": "Warning",
        "why": "One or more of your ad metrics are outside the ideal range. This may affect results.",
        "fix": "Review your ad creative, target audience, and budget distribution. Try testing 2-3 variations."
    }

def resolve_issue_dynamically(
    issue: Dict[str, Any],
    campaign_metrics: Dict[str, Any],
    trend_data: List[Dict[str, Any]],
    objective_type: str,
    currency_symbol: str = "$"
    ) -> Dict[str, Any]:
    """
    Ensures ALL issues become human-readable, specific diagnoses,
    even if no explicit signal exists.
    """
    campaign_metrics = campaign_metrics or {}
    
    # --- FAST PATH: If the issue already has specific why/fix from rules_engine (e.g., zero-data guard) ---
    if issue.get("why") and issue.get("fix") and "not delivering" in issue.get("issue", "").lower():
        return {
            "issue": issue["issue"],
            "severity": issue.get("severity", "Critical"),
            "why": issue["why"],
            "fix": issue["fix"]
        }
    
    # 1️⃣ If signal exists → use your resolver directly
    if "signal" in issue:
        return resolve_root_cause(
            signal=issue,
            campaign_metrics=campaign_metrics,
            trend_data=trend_data,
            objective_type=objective_type,
            currency_symbol=currency_symbol
        )

    # 2️⃣ No signal → infer signal from metric-level issue
    issue_name = issue.get("issue", "").lower()

    inferred_signal = None

    if "roas" in issue_name or "return" in issue_name or "sales" in issue_name:
        inferred_signal = "LOW_CONVERSION_RATE"

    elif "ctr" in issue_name or "click" in issue_name or "attention" in issue_name:
        inferred_signal = "LOW_CTR"

    elif "cpm" in issue_name or "show ad" in issue_name or "narrow" in issue_name:
        inferred_signal = "HIGH_CPM"

    # 3️⃣ If we inferred a signal → reuse your logic
    if inferred_signal:
        synthetic_signal = {
            "signal": inferred_signal,
            "metrics": {
                "ctr": float(str(campaign_metrics.get("ctr", "0")).replace("%", "") or 0),
                "frequency": float(campaign_metrics.get("frequency") or 0),
                "cpm": float(str(campaign_metrics.get("cpm", "0")).replace("$", "").replace(currency_symbol, "") or 0),
            }
        }

        return resolve_root_cause(
            signal=synthetic_signal,
            campaign_metrics=campaign_metrics,
            trend_data=trend_data,
            objective_type=objective_type,
            currency_symbol=currency_symbol
        )

    # 4️⃣ If the issue already has clear fix text from rules_engine, preserve it
    if issue.get("why") and issue.get("fix"):
        return {
            "issue": issue.get("issue", "Performance Issue Detected"),
            "severity": issue.get("severity", "Warning"),
            "why": issue["why"],
            "fix": issue["fix"]
        }

    # 5️⃣ Final fallback (plain English)
    return {
        "issue": "Performance Below Expected Range",
        "severity": "Warning",
        "why": "One or more of your ad metrics are outside the ideal range.",
        "fix": "Review your ad creative, target audience, and budget. Try testing 2-3 different versions of your ad."
    }


# --- 🆕 AUDIT UI NORMALIZATION HELPERS ---

def _normalize_audience_data(campaigns: List[Dict]) -> Dict[str, Any]:
    """Aggregates demographics across all campaigns and formats them for the UI."""
    agg = {
        "age": defaultdict(int),
        "gender": defaultdict(int),
        "region": defaultdict(int),
        "device": defaultdict(int),
        "platform": defaultdict(int)
    }
    
    total_imps = 0
    for c in campaigns:
        demo = c.get("audience_demographics", {})
        # Demo structure from _extract_audience_demographics:
        # {"age": [{"age": "18-24", "impressions": 100}, ...], "gender": [...], ...}
        
        for key in agg.keys():
            # The 'demo' object here has already been normalized by _extract_audience_demographics
            # to use keys: age, gender, location, state, device, platform.
            # We align our loop keys to match those.
            lookup_key = "state" if key == "region" else key
            
            rows = demo.get(lookup_key, [])
            for row in rows:
                # Find the value key (e.g., '18-24' for age, 'male' for gender)
                # The 'impressions' key is always present, we want the OTHER one.
                val = next((v for k, v in row.items() if k not in ["impressions", "breakdown_type", "breakdown_value"]), "unknown")
                imps = int(row.get("impressions", 0))
                agg[key][val] += imps
                if key == "age": # Use age impressions as a proxy for total weighted imps
                    total_imps += imps

    # Format Gender
    m_val = agg["gender"].get("male", 0)
    f_val = agg["gender"].get("female", 0)
    g_total = m_val + f_val
    gender_split = {
        "male": round((m_val / g_total * 100), 1) if g_total > 0 else 0,
        "female": round((f_val / g_total * 100), 1) if g_total > 0 else 0
    }

    # Format Age Distribution
    age_dist = []
    age_total = sum(agg["age"].values())
    for age_range, val in sorted(agg["age"].items()):
        age_dist.append({
            "age": age_range,
            "value": val,
            "percentage": round((val / age_total * 100), 1) if age_total > 0 else 0
        })

    # Format Geography (Top 5 regions)
    geography = []
    sorted_regions = sorted(agg["region"].items(), key=lambda x: x[1], reverse=True)[:5]
    for region, imps in sorted_regions:
        geography.append({"region": region, "impressions": imps})

    # Primary Audience (AI Insight)
    top_age = max(agg["age"].items(), key=lambda x: x[1], default=("Unknown", 0))[0]
    top_gender = max(agg["gender"].items(), key=lambda x: x[1], default=("Unknown", 0))[0]
    top_device = max(agg["device"].items(), key=lambda x: x[1], default=("Smartphone", 0))[0]
    top_platform = max(agg["platform"].items(), key=lambda x: x[1], default=("Meta", 0))[0]
    primary = f"{top_gender.capitalize()} {top_age} · {top_platform.capitalize()}"
    
    if sum(agg["age"].values()) == 0:
        return {
            "primary_audience": "Data not available",
            "is_learning": False, # Force it to show as a "step"
            "gender": {},
            "age_distribution": [],
            "geography": [],
            "message": "Insufficient data to generate a detailed demographic breakdown. This is common for accounts with limited recent history or strict privacy settings."
        }

    return {
        "primary_audience": primary,
        "gender": gender_split,
        "age_distribution": age_dist,
        "geography": geography
    }

def _compute_funnel_metrics(campaigns: List[Dict], pixel_data: Dict = None, objective_type: str = "CONVERSIONS") -> Dict[str, Any]:
    """Aggregates impressions, clicks, carts, and purchases into a funnel block."""
    totals = {"impressions": 0, "clicks": 0, "add_to_cart": 0, "purchases": 0, "conversions": 0}
    
    for c in campaigns:
        for adset in c.get("ad_sets", []):
            for day in adset.get("daily_summaries", []):
                totals["impressions"] += int(day.get("impressions") or 0)
                totals["clicks"] += int(day.get("clicks") or 0)
                totals["add_to_cart"] += int(day.get("add_to_cart") or 0)
                totals["purchases"] += int(day.get("purchases") or 0)
                totals["conversions"] += int(day.get("conversions") or day.get("results") or 0)

    # ── FALLBACK: if adset-level data is all zeros, use campaign-level daily_summaries ──
    if totals["impressions"] == 0 and totals["clicks"] == 0:
        for c in campaigns:
            for day in c.get("daily_summaries", []):
                totals["impressions"] += int(day.get("impressions") or 0)
                totals["clicks"]      += int(day.get("clicks") or 0)
                totals["add_to_cart"] += int(day.get("add_to_cart") or 0)
                totals["purchases"]   += int(day.get("purchases") or 0)
                totals["conversions"] += int(day.get("conversions") or day.get("results") or 0)

    # ── ENRICH with pixel event data for Add to Cart / Purchases ──
    if pixel_data and pixel_data.get("pixels"):
        first_pixel = pixel_data["pixels"][0]
        for event in first_pixel.get("event_stats", []):
            event_name = event.get("event_name", "").lower()
            count = int(event.get("count", 0))
            if event_name in ["addtocart", "cart"] and totals["add_to_cart"] == 0:
                totals["add_to_cart"] += count
            elif event_name in ["purchase"] and totals["purchases"] == 0:
                totals["purchases"] += count

    # Fallback/Safety: Ensure conversions includes purchases if conversions is 0 but purchases > 0
    if totals["conversions"] == 0 and totals["purchases"] > 0:
        totals["conversions"] = totals["purchases"]

    def _rate(num, den): return round((num / den * 100), 1) if den > 0 else 0.0

    steps = [
        {"key": "impressions", "label": "Impressions", "value": totals["impressions"]},
        {"key": "clicks", "label": "Clicks", "value": totals["clicks"], "rate": _rate(totals["clicks"], totals["impressions"])},
    ]

    is_ecommerce = objective_type in ["CONVERSIONS", "CATALOG_SALES", "PRODUCT_SALES", "SALES"]

    if is_ecommerce:
        steps.extend([
            {"key": "add_to_cart", "label": "Add to Cart", "value": totals["add_to_cart"], "rate": _rate(totals["add_to_cart"], totals["clicks"])},
            {"key": "purchases", "label": "Purchases", "value": totals["purchases"], "rate": _rate(totals["purchases"], totals["add_to_cart"]) or _rate(totals["purchases"], totals["clicks"]), "drop_off": _rate(totals["purchases"], totals["clicks"]) < 2.0 if totals["clicks"] > 100 else False},
        ])
    
    steps.append({"key": "conversions", "label": "Conversions" if is_ecommerce else "Leads / Sign-ups", "value": totals["conversions"]})
    
    return {"steps": steps}

def _generate_structured_recommendations(issues, budget_analysis):
    dedup = {}

    for issue in issues:
        title = issue.get("issue")
        severity = issue.get("severity", "warning").lower()

        priority_score = 100 if severity == "critical" else 60

        if title not in dedup or dedup[title]["priority_score"] < priority_score:
            dedup[title] = {
                "type": "creative" if "creative" in title.lower() else "performance",
                "title": title,
                "description": issue.get("fix", ""),
                "priority": "high" if severity == "critical" else "medium",
                "priority_score": priority_score,
                "cta": "Open Ads Manager"
            }

    cards = list(dedup.values())

    budget_recommendation = None

    if isinstance(budget_analysis, dict):
        budget_recommendation = budget_analysis.get("recommendation")

    elif isinstance(budget_analysis, list) and budget_analysis:
        budget_recommendation = budget_analysis[0].get("recommendation")


    if budget_recommendation:
        cards.append({
            "type": "budget",
            "title": "Budget Reallocation",
            "description": budget_recommendation,
            "priority": "medium",
            "priority_score": 50,
            "cta": "Adjust Budget"
        })

    return sorted(cards, key=lambda x: x["priority_score"], reverse=True)[:4]

def _generate_audience_recommendations(audience: dict) -> list:
    recommendations = []

    if audience.get("is_learning"):
        return [{
            "type": "info",
            "title": "Audience is in learning phase",
            "description": "We need more data before making scaling recommendations.",
            "priority": "low"
        }]

    gender = audience.get("gender", {})
    age = audience.get("age_distribution", [])
    geo = audience.get("geography", [])

    # GENDER
    if gender:
        top_gender = max(gender.items(), key=lambda x: x[1])
        if top_gender[1] >= 60:
            recommendations.append({
                "type": "audience",
                "title": f"{top_gender[0].capitalize()} audience dominates",
                "description": f"{top_gender[1]}% of results come from {top_gender[0]} users.",
                "priority": "high",
                "cta": "Create gender-focused creatives",
                "impact": "+12–18% CTR"
            })

    # AGE
    if age:
        top_age = max(age, key=lambda x: x["percentage"])
        if top_age["percentage"] >= 50:
            recommendations.append({
                "type": "age",
                "title": f"Scale {top_age['age']} segment",
                "description": f"{top_age['percentage']}% of performance comes from this group.",
                "priority": "high",
                "cta": "Increase budget",
                "impact": "+15–25% ROAS"
            })

    # GEO
    if len(geo) >= 2:
        top_geo = max(geo, key=lambda x: x["impressions"])
        low_geo = min(geo, key=lambda x: x["impressions"])

        recommendations.append({
            "type": "geo",
            "title": f"Scale {top_geo['region']}",
            "description": "Top performing region by delivery.",
            "priority": "medium",
            "cta": "Reallocate budget",
            "impact": "+10–18% conversions"
        })

        recommendations.append({
            "type": "geo",
            "title": f"Reduce {low_geo['region']}",
            "description": "Lowest delivery region.",
            "priority": "low",
            "cta": "Limit spend",
            "impact": "Reduce wasted spend"
        })

    return recommendations

def _build_audience_insight_cards(audience_data: Dict) -> Dict:
    if not audience_data:
        return {}
    
    gender = audience_data.get("gender", {})
    age = audience_data.get("age_distribution", [])
    geo = audience_data.get("geography", [])

    # Guard: return early if core data is missing
    if not gender or not age:
        return {
            "error_card": {
                "type": "info",
                "title": "Demographics Not Available",
                "description": "Meta API did not return audience breakdown details for these campaigns. This can happen if the audience size is too small or if 'Ad Account Settings' restrict breakdown transparency.",
                "impact": "Low",
                "metric": "N/A"
            }
        }

    # ---------- GENDER ----------
    top_gender = max(gender.items(), key=lambda x: x[1])
    gender_card = {
        "title": f"{int(top_gender[1])}% {top_gender[0].capitalize()}",
        "subtitle": f"{int(100-top_gender[1])}% {'Female' if top_gender[0]=='male' else 'Male'}",
        "insight": f"{top_gender[0].capitalize()} audience is driving majority of conversions. Consider {top_gender[0]}-focused creatives."
    }

    # ---------- AGE ----------
    top_age = max(age, key=lambda x: x["percentage"])
    age_card = {
        "segment": top_age["age"],
        "percentage": top_age["percentage"],
        "insight": f"{top_age['age']} contributes {top_age['percentage']}% of conversions. Scaling recommended."
    }

    # ---------- GEO (optional — guard against empty list) ----------
    geo_card = {}
    smart_card = {
        "title": f"Scale {top_age['age']} segment",
        "impact": "+18–24% ROAS",
        "actions": [
            f"Refine ad copy for {top_gender[0]} {top_age['age']}",
            "Test new creative for top age segment"
        ]
    }

    if geo:
        top_geo = max(geo, key=lambda x: x["impressions"])
        low_geo = min(geo, key=lambda x: x["impressions"])
        geo_card = {
            "top_region": top_geo["region"],
            "low_region": low_geo["region"]
        }
        smart_card = {
            "title": f"Increase Budget for {top_age['age']} ({top_geo['region']})",
            "impact": "+18–24% ROAS",
            "actions": [
                f"Refine ad copy for {top_gender[0]} {top_age['age']}",
                f"Reduce spend in {low_geo['region']}",
                f"Test new creative for 18–24"
            ]
        }

    result = {
        "gender_card": gender_card,
        "age_card": age_card,
        "smart_recommendation": smart_card
    }
    if geo_card:
        result["geo_card"] = geo_card
    return result

    
def generate_funnel_recommendations(funnel, objective_type="CONVERSIONS"):
    steps = {s["key"]: s for s in funnel["steps"]}

    recos = []

    imps = steps["impressions"].get("value", 0)
    clicks = steps["clicks"].get("value", 0)
    conversions = steps.get("conversions", {}).get("value", 0)

    ctr = steps["clicks"].get("rate", 0)
    
    is_ecommerce = objective_type in ["CONVERSIONS", "CATALOG_SALES", "PRODUCT_SALES", "SALES"]
    
    atcs = 0
    purchases = 0
    atc_rate = 0
    purchase_rate = 0
    
    if is_ecommerce:
        atcs = steps.get("add_to_cart", {}).get("value", 0)
        purchases = steps.get("purchases", {}).get("value", 0)
        atc_rate = steps.get("add_to_cart", {}).get("rate", 0)
        purchase_rate = steps.get("purchases", {}).get("rate", 0)

    # --- helper: format large numbers nicely ---
    def _fmt(n):
        try:
            n = float(n or 0)
            if n >= 1_000_000: return f"{n/1_000_000:.1f}M"
            if n >= 1_000: return f"{n/1_000:.1f}K"
            return str(int(n))
        except: return str(n)

    # 🔴 ZERO IMPRESSIONS (DELIVERY ISSUE)
    if imps == 0:
        recos.append({
            "type": "critical",
            "title": "Ads Are Not Showing Yet",
            "description": (
                "Your campaign has 0 impressions recorded. The ads haven't entered delivery yet. "
                "Common causes: campaign is paused, budget is not set, ads are still in Meta review "
                "(can take up to 24 hours), or a payment issue on the account."
            ),
            "cta": "Check Ad Status",
            "impact": "Unblocks all downstream funnel traffic"
        })
        return recos

    # 🔴 ZERO CLICKS
    if clicks == 0:
        recos.append({
            "type": "critical",
            "title": f"0 Clicks from {_fmt(imps)} Impressions — Creative Isn't Stopping the Scroll",
            "description": (
                f"Your ad was shown {_fmt(imps)} times but received zero clicks. "
                "This is a hook problem — people are seeing the ad and scrolling past without stopping. "
                "Replace the opening frame with a bold question, an unexpected stat, or a high-contrast visual "
                "that forces a pause within the first 2 seconds."
            ),
            "cta": "Replace Opening Creative",
            "impact": f"Even a 0.5% CTR would deliver {_fmt(int(imps * 0.005))} visitors"
        })
        return recos

    # 🟢 STRONG TOP FUNNEL
    if ctr >= 2.0:
        recos.append({
            "type": "positive",
            "title": f"Strong Click Rate at {ctr:.2f}% — Top-Funnel Creative Is Working",
            "description": (
                f"Your CTR of {ctr:.2f}% is well above the 1% industry benchmark across {_fmt(imps)} impressions. "
                f"That means {_fmt(clicks)} people clicked through. The creative is resonating — "
                "focus optimization energy on what happens after the click (landing page speed, messaging match, CTA)."
            ),
            "cta": "Scale Budget on This Audience",
            "impact": f"Doubling budget at same CTR → ~{_fmt(clicks * 2)} clicks"
        })

    # 🟡 WEAK TOP FUNNEL
    elif ctr < 1.0 and imps >= 10_000:
        expected_clicks = int(imps * 0.01)
        missed_clicks   = max(0, expected_clicks - clicks)
        recos.append({
            "type": "warning",
            "title": f"Low Click Rate: {ctr:.2f}% CTR on {_fmt(imps)} Impressions",
            "description": (
                f"Only {_fmt(clicks)} out of {_fmt(imps)} people clicked ({ctr:.2f}% CTR). "
                f"At a typical 1% benchmark you'd expect ~{_fmt(expected_clicks)} clicks — "
                f"so roughly {_fmt(missed_clicks)} clicks are being lost each cycle. "
                "Run an A/B test: keep spend the same but swap the opening frame for motion, "
                "a question, or a bold benefit headline placed in the first 3 seconds."
            ),
            "cta": "A/B Test Creative Hook",
            "impact": f"Raising CTR to 1% adds ~{_fmt(missed_clicks)} clicks at no extra spend"
        })

    # 🔴 CLICKS BUT NO ADD-TO-CART
    if is_ecommerce and clicks >= 100 and atcs == 0:
        recos.append({
            "type": "critical",
            "title": f"{_fmt(clicks)} Clicks, 0 Add-to-Carts — Landing Page Is Losing Everyone",
            "description": (
                f"{_fmt(clicks)} people clicked your ad but not one added to cart. "
                "The landing page is either too slow (test on 4G mobile), the product headline doesn't match "
                "the ad promise, or the 'Add to Cart' button isn't visible above the fold. "
                "Check all three before any other change."
            ),
            "cta": "Audit Landing Page on Mobile",
            "impact": f"A 5% add-to-cart rate on {_fmt(clicks)} clicks = {int(clicks * 0.05)} captured carts"
        })
        
    # 🔴 CLICKS BUT NO CONVERSIONS (LEAD GEN)
    elif not is_ecommerce and clicks >= 100 and conversions == 0:
        recos.append({
            "type": "critical",
            "title": f"{_fmt(clicks)} Clicks, 0 Sign-ups — Landing Page Is Losing Everyone",
            "description": (
                f"{_fmt(clicks)} people clicked your ad but not one signed up. "
                "The landing page is either too slow (test on 4G mobile), the headline doesn't match "
                "the ad promise, or the lead form / WhatsApp button isn't visible above the fold. "
                "Check all three before any other change."
            ),
            "cta": "Audit Landing Page on Mobile",
            "impact": f"A 5% conversion rate on {_fmt(clicks)} clicks = {int(clicks * 0.05)} captured leads"
        })

    # 🟡 LOW ADD-TO-CART RATE
    elif is_ecommerce and clicks >= 50 and atcs > 0 and atc_rate < 8.0:
        gap = max(0, int(clicks * 0.08) - atcs)
        recos.append({
            "type": "warning",
            "title": f"Low Add-to-Cart Rate: {atc_rate:.1f}% ({_fmt(atcs)} carts from {_fmt(clicks)} clicks)",
            "description": (
                f"Only {atc_rate:.1f}% of {_fmt(clicks)} visitors added to cart. "
                f"An 8–12% rate is typical for this objective — you'd need {_fmt(gap)} more carts to hit 8%. "
                "Add photo reviews, highlight the strongest benefit above the fold, "
                "and ensure the price + buy button are immediately visible on mobile."
            ),
            "cta": "Optimize Product Page",
            "impact": f"Reaching 8% ATC rate = {_fmt(gap)} more carts from existing clicks"
        })
        
    # 🟡 LOW CONVERSION RATE (LEAD GEN)
    elif not is_ecommerce and clicks >= 50 and conversions > 0 and (conversions/clicks*100) < 5.0:
        cv_rate = (conversions/clicks*100)
        gap = max(0, int(clicks * 0.05) - conversions)
        recos.append({
            "type": "warning",
            "title": f"Low Conversion Rate: {cv_rate:.1f}% ({_fmt(conversions)} leads from {_fmt(clicks)} clicks)",
            "description": (
                f"Only {cv_rate:.1f}% of {_fmt(clicks)} visitors signed up. "
                f"A 5–10% rate is typical for this objective — you'd need {_fmt(gap)} more leads to hit 5%. "
                "Simplify your lead form or add social proof above the fold."
            ),
            "cta": "Optimize Landing Page",
            "impact": f"Reaching 5% conversion rate = {_fmt(gap)} more leads from existing clicks"
        })

    # 🔴 CHECKOUT ABANDONMENT
    if is_ecommerce and atcs > 0 and purchase_rate < 50:
        abandoned = atcs - purchases
        recos.append({
            "type": "critical",
            "title": f"Checkout Abandonment: {_fmt(abandoned)} of {_fmt(atcs)} Carts Never Purchased",
            "description": (
                f"{_fmt(atcs)} people added to cart but only {_fmt(purchases)} completed the purchase "
                f"({purchase_rate:.1f}% checkout rate). {_fmt(abandoned)} carts were abandoned. "
                "Top causes: unexpected shipping fee at the last step, forced account creation, or slow payment page. "
                "Show total cost (including shipping) earlier and add a guest-checkout option."
            ),
            "cta": "Fix Checkout Friction",
            "impact": f"Recovering 30% of lost carts = {int(abandoned * 0.3)} additional purchases"
        })

    return recos[:4]

def _generate_audit_ui_block(campaigns: List[Dict], issues: List[Dict], budget_analysis: Dict, pixel_data: Dict = None, objective_type: str = "CONVERSIONS") -> Dict[str, Any]:
    audience_block = _normalize_audience_data(campaigns)

    audience_recommendations = _generate_audience_recommendations(audience_block)
    
    audience_insights = _build_audience_insight_cards(audience_block)
    
    funnel_data = _compute_funnel_metrics(campaigns, pixel_data=pixel_data, objective_type=objective_type)
    funnel_recommendations = generate_funnel_recommendations(funnel_data, objective_type=objective_type)

    return {
        "audit_ui_version": 1,
        "audience": audience_block,
        "audience_insights": audience_insights, 
     #   "audience_recommendations": audience_recommendations,   # ⭐ NEW
        "funnel": funnel_data,
        "funnel_recommendations": funnel_recommendations,
       # "recommendations": _generate_structured_recommendations(issues, budget_analysis)
    }

# --- 5. MAIN REPORT NODE ---
async def generate_audit_insights_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Compiles all analysis data into the final audit report.
    """
    # --- AUDIT FLOW LOGGING ---
    audit_logger = get_audit_logger()
    
    status_logger = get_task_logger(config)
    await status_logger.start_step("Generating Pinpoint Analysis")
    
    logger.info("--- 🔍 [DEBUG] Starting Insights Generator ---")
    
    new_state = dict(state)
    campaigns = new_state.get("meta_ads_data", [])
    # =================================================
    # 🆕 EXTRACT AD SET DAILY DATA (ADD ONLY)
    # =================================================
    adset_daily_trends = _generate_adset_daily_trends(campaigns)
    # =================================================
    # 🆕 EXTRACT AD DAILY DATA (ADD ONLY)
    # =================================================
    ad_daily_trends = _generate_ad_daily_trends(campaigns)


    objective_analysis = new_state.get("objective_analysis", [])
    raw_issues = new_state.get("objective_aware_issues", [])
    creatives = new_state.get("creatives", [])
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="compile_report",
            file_name="insights_generator.py",
            input_data={
                "campaigns_count": len(campaigns),
                "issues_count": len(raw_issues),
                "creatives_count": len(creatives),
                "has_pixel_data": bool(new_state.get("pixel_data"))
            }
        )
        audit_logger.log_processing_step("Calculating health score and severity...")

    # A. Refine Issues (Using Friend's "Refinement" Logic)
    # A. Resolve Root Causes from Signals (NEW LOGIC)
    # A. Resolve Root Causes from Signals (NEW LOGIC)
       # ------------------------------------------------
    # A. RESOLVE ROOT CAUSES
    # ------------------------------------------------
    issues = []

    unified_trends = _generate_comprehensive_trend_data(campaigns)
    
    # Get Currency
    currency_code = new_state.get("ad_account_currency", "USD")
    currency_symbol = get_currency_symbol(currency_code)

    metrics_map = {}
    for campaign in campaigns:
        if not campaign or not isinstance(campaign, dict):
            continue
        
        c_id = str(campaign.get("id"))
        obj_data = next(
            (o for o in objective_analysis if str(o["campaign_id"]) == c_id),
            None
        )
        obj_type = obj_data["objective_type"] if obj_data else "UNKNOWN"
        metrics_map[c_id] = calculate_granular_metrics(campaign, obj_type, currency_symbol)

    for raw_issue in raw_issues:
        campaign_name = raw_issue.get("campaign")
        
        # If no campaign name provided by LLM, try to assign the first available campaign
        if not campaign_name and campaigns:
            campaign_name = campaigns[0].get("name")
        elif not campaign_name:
            campaign_name = "Account Level"

        campaign = next(
            (c for c in campaigns if c.get("name") == campaign_name),
            None
        )
        
        # --- HALLUCINATION GUARD ---
        # If the campaign name comes from the user requirement but isn't in 
        # our actual Meta data list, skip it to prevent ID mapping hallucinations.
        # (Exception: if the LLM explicitly returns "Account Level" or similar global issues)
        if not campaign and campaign_name not in ["Account Level", "Global"]:
            logger.warning(f"⚠️ [HALLUCINATION GUARD] Skipping issue for '{campaign_name}' - campaign not found in Meta data.")
            continue

        c_id = str(campaign.get("id")) if campaign else ""
        obj_type = "UNKNOWN"
        if c_id:
            obj_data = next(
                (o for o in objective_analysis if str(o["campaign_id"]) == c_id),
                None
            )
            obj_type = obj_data["objective_type"] if obj_data else "UNKNOWN"

        # If the issue comes from Deep Diagnosis (Rework v2), it's already perfectly formatted
        if "root_cause" in raw_issue and "fix" in raw_issue:
            resolved = {
                "issue": raw_issue.get("issue", "Setup Issue"),
                "root_cause": raw_issue.get("root_cause", ""),
                "fix": raw_issue.get("fix", ""),
                "severity": raw_issue.get("severity", "warning"),
                "impact": raw_issue.get("impact", ""),
                "metric": "Configuration"
            }
        else:
            # Fallback for old rules engine output
            resolved = resolve_issue_dynamically(
                issue=raw_issue,
                campaign_metrics=metrics_map.get(c_id, {}),
                trend_data=unified_trends,
                objective_type=obj_type,
                currency_symbol=currency_symbol
            )

        resolved.update({
            "campaign": campaign_name,
            "objective": obj_type,
            "evidence": raw_issue.get("evidence", "")
        })

        issues.append(resolved)


    # ------------------------------------------------
    # A.2 EXTRACT FUNNEL & CREATIVE ISSUES
    # ------------------------------------------------
    if audit_logger:
        audit_logger.log_processing_step("Compiling creative analysis section...")
    creative_report = _analyze_creatives_section(creatives)

    # Extract dominant objective type for funnel logic
    dominant_obj_type = "UNKNOWN"
    if campaigns and objective_analysis:
        first_c_id = str(campaigns[0].get("id"))
        obj_data = next((o for o in objective_analysis if str(o["campaign_id"]) == first_c_id), None)
        dominant_obj_type = obj_data["objective_type"] if obj_data else "UNKNOWN"

    pixel_data = new_state.get("pixel_data", {})
    funnel_data = _compute_funnel_metrics(campaigns, pixel_data=pixel_data, objective_type=dominant_obj_type)
    funnel_recommendations = generate_funnel_recommendations(funnel_data, objective_type=dominant_obj_type)

    # Append critical funnel issues
    for f_rec in funnel_recommendations:
        if f_rec.get("type") == "critical":
            issues.append({
                "issue": f"Funnel Drop-off: {f_rec.get('title')}",
                "severity": "Critical",
                "why": f_rec.get("description", ""),
                "fix": f_rec.get("cta", "Fix Landing Page"),
                "fix_details": f"Impact: {f_rec.get('impact', '')}"
            })

    # Append critical creative issues
    if creative_report.get("details"):
        for c_det in creative_report["details"]:
            if c_det.get("status") == "Critical Fix Needed":
                issues.append({
                    "issue": f"Creative Issue: {c_det.get('name')}",
                    "severity": "Critical",
                    "why": c_det.get("audit_feedback_simple") or c_det.get("audit_feedback", ""),
                    "fix": "Fix Ad-to-Landing-Page Mismatch",
                    "fix_details": c_det.get("landing_page_feedback") or "Update the creative or landing page to match."
                })


    # B. Health Score & Severity Logic
    if not campaigns:
        health_score = 0
        grade = "N/A"
        severity = "info"
        alert_title = "Account is Empty"
        alert_msg = "We couldn't find any active or recent campaigns to audit. Please check your Meta Ad Account."
    else:
        warnings = len([i for i in issues if i.get("severity", "").lower() == "warning"])
        criticals = len([i for i in issues if i.get("severity", "").lower() == "critical"])
        
        # Start at 100, deduct heavily for critical issues
        health_score = max(0, 100 - (warnings * 5) - (criticals * 15))
        
        # CRITICAL FIX: If ANY critical issue exists, the score MUST NOT be A or B (cap at 60)
        if criticals > 0:
            health_score = min(health_score, 60)
            
        grade = "A" if health_score >= 80 else "B" if health_score >= 60 else "C" if health_score >= 40 else "F"
        
        if audit_logger:
            audit_logger.log_processing_step(f"Health Score: {health_score} (Grade {grade}) - {criticals} critical, {warnings} warnings")
        
        # 2. Alert/Severity Logic
        if criticals > 0:
            # Generate descriptive alert message based on actual issues
            issue_names = [i.get("issue", "") for i in issues if i.get("severity", "").lower() == "critical"]
            if any("not delivering" in name.lower() for name in issue_names):
                severity, alert_title = "critical", "Campaigns Not Running"
                alert_msg = f"{criticals} campaign(s) haven't started delivering yet — check your setup."
            elif any("click" in name.lower() or "attention" in name.lower() for name in issue_names):
                severity, alert_title = "critical", "Ads Not Getting Clicks"
                alert_msg = f"{criticals} ad(s) need creative changes — people aren't clicking."
            else:
                severity, alert_title = "critical", "Issues Need Your Attention"
                alert_msg = f"{criticals} issue(s) found that need fixing to improve performance."
        elif warnings > 0:
            severity, alert_title = "warning", "Room for Improvement"
            alert_msg = f"{warnings} thing(s) you can optimize to get better results."
        else:
            severity, alert_title = "healthy", "Everything Looks Good"
            alert_msg = "Your campaigns are running well. No issues detected."
    
    if audit_logger:
        audit_logger.log_decision("Alert Level", f"{severity.upper()} - {alert_title}")

    # C. Granular Data Table
    if audit_logger:
        audit_logger.log_processing_step("Building granular metrics table per campaign...")
    
    granular_report = []
    for campaign in campaigns:
        c_id = str(campaign.get("id"))
        obj_data = next((o for o in objective_analysis if str(o["campaign_id"]) == c_id), None)
        obj_type = obj_data["objective_type"] if obj_data else "UNKNOWN"
        granular_report.append(calculate_granular_metrics(campaign, obj_type, currency_symbol))

    # D. Creative Analysis
    # (Already compiled above to extract issues)

    # E. Trends (Unified List) & Context
    unified_trends = _generate_comprehensive_trend_data(campaigns)

    has_issues = len(issues) > 0
    spotlight_issue = issues[0] if has_issues else {}
    issue_title = spotlight_issue.get("issue", "System Healthy")
    issue_evidence = spotlight_issue.get("evidence", "")
    recommendation = spotlight_issue.get("fix", "Scale budget.")
    
    context_data = _get_context_engine(issue_title, issue_evidence, currency_symbol)
    
    # 🆕 Native AI Text Generation for Spotlight Card
    if has_issues:
        how_body = spotlight_issue.get("fix_details") or spotlight_issue.get("fix")
        prompt = f"""You are an expert Meta Ads Strategist.
We have detected a critical issue with a campaign.

Raw Issue Details:
- Title: {issue_title}
- Why it's happening: {spotlight_issue.get("why")}
- Proposed Fix/Impact: {how_body}

Your task is to rewrite these details into a set of highly engaging, simple, and conversational UI card strings.
- Keep the language punchy, empathetic, and actionable.
- Do NOT use robotic templated language (like "Impact: X"). Write it conversationally.
- "issue_simple": A 1-2 sentence simple explanation of what is going wrong.
- "why_text" and "why_simple": A detailed but easy-to-read explanation of why this matters.
- "recommendation_title": A short, 3-5 word action title (e.g., "Audit Mobile Landing Page").
- "recommendation_simple" and "how_simple": A 1-2 sentence explanation of exactly what they need to do to fix it, and what the expected impact is.
"""
        try:
            llm_card = await call_llm_with_structured_output(prompt, SpotlightCardContent, model_type='fast')
            if llm_card:
                context_data["why"] = llm_card.why_text
                context_data["why_simple"] = llm_card.why_simple
                context_data["how"] = llm_card.how_simple
                context_data["how_simple"] = llm_card.how_simple
                # Replace the issue title with the LLM's conversational version for the card
                issue_title = llm_card.issue_simple 
                recommendation = llm_card.recommendation_title
            else:
                # Fallback to rigid logic if LLM fails
                if spotlight_issue.get("why") and spotlight_issue.get("fix"):
                    context_data["why"] = spotlight_issue.get("why")
                    context_data["why_simple"] = spotlight_issue.get("why")
                    context_data["how"] = how_body
                    context_data["how_simple"] = how_body
        except Exception as e:
            logger.error(f"Failed to generate structured LLM spotlight card: {e}")
            if spotlight_issue.get("why") and spotlight_issue.get("fix"):
                context_data["why"] = spotlight_issue.get("why")
                context_data["why_simple"] = spotlight_issue.get("why")
                context_data["how"] = how_body
                context_data["how_simple"] = how_body
    
    # Graph Series for sparklines
    graph_series = _extract_metric_series(unified_trends, "CTR") # Default to CTR
    
    if audit_logger:
        audit_logger.log_processing_step("Generating performance trends and forecasts...")
        
    budget = state.get("budget_strategy_analysis")
    plan = state.get("budget_execution_plan")

    # Pixel data for funnel enrichment
    # (Already retrieved above)

    # 6. Final Payload Construction
    new_state["ai_generated_report"] = {
        "summary": {
            "health_score": health_score,
            "health_grade": grade,
            "verdict": alert_title,
            "quick_summary": f"Score: {health_score}. {alert_title}.",
            "severity": severity,
            "alert_title": alert_title,
            "alert_description": alert_msg
        },
        "issues": issues, 
        "data_table": granular_report,
        "creative_analysis": creative_report,
        
        "budget_strategy_analysis": budget,
        "budget_execution_plan": plan,
        
        "spotlight_card": {
            "has_issue": has_issues,
            "issue_title": issue_title,
            "issue_simple": context_data.get("why_simple", "We found an issue that may be affecting your results."),
            "why_text": context_data["why"], 
            "recommendation_title": recommendation,
            "recommendation_simple": context_data.get("how_simple", "Try testing different versions of your ad."),
            "granular_drill_down": granular_report[0] if granular_report else None,
            
            "educational_content": {
                # Technical explanations (for advanced users)
                "why_text": context_data["why"],
                "how_text": context_data["how"],
                # Simple explanations (for everyone)
                "why_simple": context_data.get("why_simple", "We found something that needs attention."),
                "how_simple": context_data.get("how_simple", "Try a different approach with your ad.")
            },
            
            "forecast": {
                "impact_text_items": [
                    { "label": "Expected CTR", "value": "0.85%", "direction": "up" },
                    { "label": "Engagement", "value": "High", "direction": "up" },
                    { "label": "Wasted Spend", "value": "0%", "direction": "down" }
                ],
                "available_metrics": ["CTR", "ENGAGEMENT", "CPA"],
                "graph_series": graph_series, # UI friendly sparkline data
                "trend_direction": "up"
            },

            "why_this_matters": {
                "metrics": {
                    "CTR": _extract_metric_series(unified_trends, "CTR"),
                    "ENGAGEMENT": _extract_metric_series(unified_trends, "ENGAGEMENT"),
                    "CPA": _extract_metric_series(unified_trends, "CPA")
                }
            }
        },
        
        "performance_trend": {
             "default_metric": "CTR",
             "series_data": unified_trends,
             "adset_performance": adset_daily_trends,
             "ad_performance": ad_daily_trends # Contains the cleaned List[Dict] with display_date
        },
        # --- Meta Pixel Audit ---
        "meta_pixel_audit": new_state.get("pixel_data", {}),
        
        # --- Sentiment Analysis (From Friend's Logic) ---
        "sentiment_analysis": new_state.get("sentiment_data", {}),

        # --- Deep Diagnosis (Rework v2) ---
        "deep_diagnosis_summary": new_state.get("deep_diagnosis", {}).get("overall_assessment", ""),
        "clarification_questions": new_state.get("clarification_questions", []),

        # --- Audience Demographics (age, gender, location, device, platform) ---
        "audience_demographics": _extract_audience_demographics(campaigns),

        # --- 🆕 ADDED: Frontend-Ready Audit UI Block ---
        "audit_ui": _generate_audit_ui_block(campaigns, issues, budget, pixel_data=pixel_data, objective_type=dominant_obj_type),
    }
 
    # Adjust health score if sentiment is negative (Friend's Sentiment Logic)
    sentiment_data = new_state.get("sentiment_data", {})
    if sentiment_data and sentiment_data.get("ad_health_score", 100) < 60:
        # Factor in sentiment health (20% weight)
        sentiment_health = sentiment_data.get("ad_health_score", 100)
        combined_health = int(health_score * 0.8 + sentiment_health * 0.2)
        
        new_state["ai_generated_report"]["summary"]["health_score"] = combined_health
        new_state["ai_generated_report"]["summary"]["quick_summary"] = f"Score: {combined_health}. {alert_title}."
        
        if combined_health < health_score:
            impact = health_score - combined_health
            new_state["ai_generated_report"]["summary"]["sentiment_impact"] = f"Sentiment reduced score by {impact} points"
    
    # --- AUDIT LOGGING: Node Complete ---
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="compile_report",
            output_data={
                "health_score": new_state["ai_generated_report"]["summary"]["health_score"],
                "health_grade": grade,
                "severity": severity,
                "issues_count": len(issues),
                "campaigns_in_report": len(granular_report),
                "creatives_analyzed": creative_report.get("count", 0)
            },
            success=True
        )
        
        # Complete the entire audit workflow
        audit_logger.complete_audit(new_state)
    
    # --- SIGNAL AGGREGATION ---
    # Aggregate structured signals from all modules for efficient LLM context
    if HAS_SIGNAL_AGGREGATOR:
        try:
            aggregated = SignalAggregator.aggregate(new_state)
            new_state["aggregated_signals"] = aggregated.model_dump()
            
            if audit_logger:
                audit_logger.log_processing_step(
                    f"Signals aggregated: {aggregated.get_active_signal_count()}/6 active, "
                    f"{len(aggregated.correlations)} correlations"
                )
            
            logger.info(
                f"📊 [SIGNALS] Aggregation complete: {aggregated.get_active_signal_count()}/6 signals, "
                f"{len(aggregated.correlations)} correlations detected"
            )
        except Exception as e:
            logger.error(f"📊 [SIGNALS] Aggregation failed: {e}")
            new_state["aggregated_signals"] = {}
    else:
        new_state["aggregated_signals"] = {}
    
    logger.info("🔍 [DEBUG] Report Generation Complete.")
    await status_logger.complete_step("Audit Insights Generated")
    return new_state