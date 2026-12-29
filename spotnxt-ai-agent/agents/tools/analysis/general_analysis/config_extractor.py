# agents/tools/analysis/general_analysis/config_extractor.py
"""
AUDIT REWORK v2 — Configuration Extractor Node

Parses the raw targeting, placement, scheduling, and conversion setup
from each ad set into a structured, human-readable format that the
LLM can reason about.  Previous audit pipeline ignored this data entirely.
"""

import logging
from typing import Dict, Any, List
from datetime import datetime, timezone
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger

try:
    from utils.audit_logger import get_audit_logger
except ImportError:
    def get_audit_logger(): return None

logger = logging.getLogger(__name__)


# =========================================================
# HELPERS
# =========================================================

def _parse_targeting(targeting: dict) -> Dict[str, Any]:
    """Extract human-readable targeting details from Meta's targeting spec."""
    if not targeting:
        return {"summary": "No targeting configured", "is_broad": True}

    result = {}

    # --- Age & Gender ---
    result["age_min"] = targeting.get("age_min", 18)
    result["age_max"] = targeting.get("age_max", 65)
    age_range = result["age_max"] - result["age_min"]

    genders = targeting.get("genders", [])
    gender_map = {1: "male", 2: "female"}
    result["genders"] = [gender_map.get(g, "all") for g in genders] if genders else ["all"]

    # --- Geo Locations ---
    geo = targeting.get("geo_locations", {})
    result["countries"] = geo.get("countries", [])
    result["regions"] = [r.get("name", r.get("key", "")) for r in geo.get("regions", [])]
    result["cities"] = [c.get("name", c.get("key", "")) for c in geo.get("cities", [])]
    result["location_types"] = geo.get("location_types", ["home"])

    # --- Detailed Targeting (Interests, Behaviors, Demographics) ---
    flex_spec = targeting.get("flexible_spec", [])
    interests = []
    behaviors = []
    demographics_targeting = []

    for spec_group in flex_spec:
        for item in spec_group.get("interests", []):
            interests.append(item.get("name", str(item.get("id", ""))))
        for item in spec_group.get("behaviors", []):
            behaviors.append(item.get("name", str(item.get("id", ""))))
        for item in spec_group.get("work_employers", []):
            demographics_targeting.append(f"Employer: {item.get('name', '')}")
        for item in spec_group.get("education_schools", []):
            demographics_targeting.append(f"School: {item.get('name', '')}")

    # Also check top-level interests (non-flexible)
    for item in targeting.get("interests", []):
        interests.append(item.get("name", str(item.get("id", ""))))
    for item in targeting.get("behaviors", []):
        behaviors.append(item.get("name", str(item.get("id", ""))))

    result["interests"] = interests
    result["behaviors"] = behaviors
    result["demographics_targeting"] = demographics_targeting
    result["interest_count"] = len(interests)

    # --- Custom Audiences ---
    custom_audiences = targeting.get("custom_audiences", [])
    result["custom_audiences"] = [
        {"id": ca.get("id", ""), "name": ca.get("name", "Unknown")}
        for ca in custom_audiences
    ]
    result["has_custom_audience"] = len(custom_audiences) > 0

    excluded_cas = targeting.get("excluded_custom_audiences", [])
    result["excluded_custom_audiences"] = [
        {"id": ca.get("id", ""), "name": ca.get("name", "Unknown")}
        for ca in excluded_cas
    ]

    # --- Lookalike Detection ---
    result["has_lookalike"] = any(
        "lookalike" in (ca.get("name", "")).lower()
        for ca in custom_audiences
    )

    # --- Exclusions ---
    exclusions = targeting.get("exclusions", {})
    excluded_interests = []
    for item in exclusions.get("interests", []):
        excluded_interests.append(item.get("name", ""))
    result["excluded_interests"] = excluded_interests

    # --- Placement Targeting ---
    result["publisher_platforms"] = targeting.get("publisher_platforms", [])
    result["facebook_positions"] = targeting.get("facebook_positions", [])
    result["instagram_positions"] = targeting.get("instagram_positions", [])
    result["device_platforms"] = targeting.get("device_platforms", [])

    is_auto_placement = not targeting.get("publisher_platforms")
    result["is_automatic_placement"] = is_auto_placement

    # --- Locales ---
    result["locales"] = targeting.get("locales", [])

    # --- Audience Size Assessment ---
    is_narrow = (
        age_range <= 10
        and len(result["countries"]) <= 1
        and len(interests) <= 3
        and not result["has_custom_audience"]
    )
    is_broad = (
        age_range >= 40
        and len(interests) == 0
        and not result["has_custom_audience"]
        and not result["has_lookalike"]
        and result["genders"] == ["all"]
    )
    result["audience_assessment"] = (
        "very_narrow" if is_narrow and age_range <= 5 else
        "narrow" if is_narrow else
        "broad" if is_broad else
        "balanced"
    )

    # --- Human Summary ---
    parts = []
    if result["genders"] != ["all"]:
        parts.append(f"{'/'.join(result['genders']).capitalize()}")
    parts.append(f"Age {result['age_min']}-{result['age_max']}")
    if result["cities"]:
        parts.append(f"Cities: {', '.join(result['cities'][:5])}")
    elif result["regions"]:
        parts.append(f"Regions: {', '.join(result['regions'][:5])}")
    elif result["countries"]:
        parts.append(f"Countries: {', '.join(result['countries'])}")
    if interests:
        parts.append(f"Interests: {', '.join(interests[:5])}")
        if len(interests) > 5:
            parts.append(f"+{len(interests)-5} more")
    if result["has_custom_audience"]:
        parts.append(f"{len(custom_audiences)} Custom Audience(s)")
    if result["has_lookalike"]:
        parts.append("Lookalike")

    result["summary"] = " · ".join(parts) if parts else "Broad targeting (no filters)"

    return result


def _parse_promoted_object(promoted_object: dict) -> Dict[str, Any]:
    """Extract conversion/destination setup from promoted_object."""
    if not promoted_object:
        return {"type": "none", "summary": "No promoted object configured"}

    result = {}
    if promoted_object.get("pixel_id"):
        result["pixel_id"] = promoted_object["pixel_id"]
    if promoted_object.get("custom_event_type"):
        result["custom_event_type"] = promoted_object["custom_event_type"]
    if promoted_object.get("page_id"):
        result["page_id"] = promoted_object["page_id"]
    if promoted_object.get("application_id"):
        result["application_id"] = promoted_object["application_id"]
    if promoted_object.get("offline_conversion_data_set_id"):
        result["offline_dataset_id"] = promoted_object["offline_conversion_data_set_id"]

    # Determine type
    if result.get("application_id"):
        result["type"] = "app"
    elif result.get("page_id") and not result.get("pixel_id"):
        result["type"] = "page"
    elif result.get("pixel_id"):
        result["type"] = "pixel"
    else:
        result["type"] = "unknown"

    return result


def _detect_destination_type(adset: dict) -> str:
    """Determine where users land after clicking the ad."""
    # Meta provides this directly in newer API versions
    dest = adset.get("destination_type", "")
    if dest:
        return dest.upper()

    # Fallback: infer from optimization_goal + promoted_object
    opt_goal = (adset.get("optimization_goal") or "").upper()
    promo = adset.get("promoted_object", {}) or {}

    if "LEAD" in opt_goal and promo.get("page_id") and not promo.get("pixel_id"):
        return "INSTANT_FORM"
    if promo.get("application_id"):
        return "APP"
    if "LANDING_PAGE" in opt_goal or "LINK_CLICK" in opt_goal:
        return "WEBSITE"

    return "UNKNOWN"


# =========================================================
# MAIN NODE
# =========================================================

async def extract_config_node(
    state: AgentState,
    config: RunnableConfig
) -> Dict[str, Any]:
    """
    Extracts and structures ALL campaign/adset configuration data
    so the LLM can reason about targeting, placements, forms, and setup issues.
    """
    audit_logger = get_audit_logger()
    status_logger = get_task_logger(config)
    await status_logger.start_step("Extracting Campaign Configuration")

    logger.info("--- 🔧 [CONFIG] Starting Configuration Extraction ---")

    campaigns = state.get("meta_ads_data", [])

    if audit_logger:
        audit_logger.log_node_start(
            node_name="extract_config",
            file_name="config_extractor.py",
            input_data={"campaigns_count": len(campaigns)}
        )

    configurations = []
    total_adsets = 0
    total_ads = 0

    for campaign in campaigns:
        c_id = str(campaign.get("id", ""))
        c_name = campaign.get("name", "Unknown")

        campaign_config = {
            "campaign_id": c_id,
            "campaign_name": c_name,
            "objective": campaign.get("objective", "UNKNOWN"),
            "status": campaign.get("status", "UNKNOWN"),
            "effective_status": campaign.get("effective_status", campaign.get("status", "UNKNOWN")),
            "buying_type": campaign.get("buying_type", "AUCTION"),
            "special_ad_categories": campaign.get("special_ad_categories", []),
            "daily_budget": float(campaign.get("daily_budget", 0) or 0),
            "lifetime_budget": float(campaign.get("lifetime_budget", 0) or 0),
            "budget_remaining": float(campaign.get("budget_remaining", 0) or 0),
            "bid_strategy": campaign.get("bid_strategy", "LOWEST_COST_WITHOUT_CAP"),
            "start_time": campaign.get("start_time"),
            "stop_time": campaign.get("stop_time"),
            "created_time": campaign.get("created_time"),
            "campaign_budget_optimization": campaign.get("campaign_budget_optimization", False),
            "issues_info": campaign.get("issues_info", []),
            "ad_sets": [],
        }

        # Calculate campaign age in days
        if campaign.get("created_time"):
            try:
                created = datetime.fromisoformat(
                    campaign["created_time"].replace("Z", "+00:00").split("+")[0]
                )
                campaign_config["days_running"] = (datetime.utcnow() - created).days
            except Exception:
                campaign_config["days_running"] = None
        else:
            campaign_config["days_running"] = None

        for adset in campaign.get("ad_sets", []):
            s_id = str(adset.get("id", ""))
            total_adsets += 1

            targeting_raw = adset.get("targeting", {}) or {}
            targeting_parsed = _parse_targeting(targeting_raw)
            promoted_obj = _parse_promoted_object(adset.get("promoted_object", {}))
            dest_type = _detect_destination_type(adset)

            # Learning phase info
            learning_info = adset.get("learning_stage_info", {}) or {}

            adset_config = {
                "adset_id": s_id,
                "adset_name": adset.get("name", "Unknown"),
                "status": adset.get("status", "UNKNOWN"),
                "effective_status": adset.get("effective_status", adset.get("status", "UNKNOWN")),
                "configured_status": adset.get("configured_status", ""),

                # Budget & Bidding
                "daily_budget": float(adset.get("daily_budget", 0) or 0),
                "lifetime_budget": float(adset.get("lifetime_budget", 0) or 0),
                "bid_strategy": adset.get("bid_strategy", ""),
                "bid_amount": adset.get("bid_amount"),
                "optimization_goal": adset.get("optimization_goal", "NONE"),
                "billing_event": adset.get("billing_event", "IMPRESSIONS"),

                # Schedule
                "start_time": adset.get("start_time"),
                "end_time": adset.get("end_time"),
                "adset_schedule": adset.get("adset_schedule", []),

                # Targeting (parsed)
                "targeting": targeting_parsed,
                "targeting_summary": targeting_parsed.get("summary", ""),

                # Conversion Setup
                "destination_type": dest_type,
                "promoted_object": promoted_obj,

                # Delivery Status
                "learning_stage": learning_info.get("status", "UNKNOWN"),
                "issues_info": adset.get("issues_info", []),

                # Attribution
                "attribution_spec": adset.get("attribution_spec", []),

                # Ads
                "ads": [],
            }

            for ad in adset.get("ads", []):
                total_ads += 1
                creative = ad.get("creative", {}) or {}
                oss = creative.get("object_story_spec", {}) or {}
                link_data = oss.get("link_data", {}) or {}

                ad_config = {
                    "ad_id": str(ad.get("id", "")),
                    "ad_name": ad.get("name", "Unknown"),
                    "status": ad.get("status", "UNKNOWN"),
                    "effective_status": ad.get("effective_status", ad.get("status", "UNKNOWN")),
                    "configured_status": ad.get("configured_status", ""),
                    "call_to_action_type": (
                        creative.get("call_to_action_type")
                        or (link_data.get("call_to_action", {}) or {}).get("type", "UNKNOWN")
                    ),
                    "destination_url": (
                        creative.get("link_url")
                        or link_data.get("link", "")
                    ),
                    "creative_id": creative.get("id", ""),
                    "creative_name": creative.get("name", ""),
                    "tracking_specs": ad.get("tracking_specs", []),
                    "conversion_specs": ad.get("conversion_specs", []),
                }
                adset_config["ads"].append(ad_config)

            campaign_config["ad_sets"].append(adset_config)

        configurations.append(campaign_config)

    if audit_logger:
        audit_logger.log_node_complete(
            node_name="extract_config",
            output_data={
                "campaigns_parsed": len(configurations),
                "adsets_parsed": total_adsets,
                "ads_parsed": total_ads,
            },
            success=True
        )

    logger.info(
        f"🔧 [CONFIG] Extracted config for {len(configurations)} campaigns, "
        f"{total_adsets} ad sets, {total_ads} ads"
    )
    await status_logger.complete_step(
        f"Extracted configuration for {total_adsets} ad sets"
    )

    return {"campaign_configurations": configurations}
