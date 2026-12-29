# services/campaign_publisher.py
"""
Campaign Publisher Service — Multi-Variant Edition

Orchestrates the full nested Meta Ads publish flow:
  Step 1 – Create Campaign (once)
  Step 2 – For each Ad Set in payload["ad_sets"]:
      Step 2a – Create Ad Set
      Step 2b – Resolve page_id (once)
      Step 2c – For each Ad in ad_set["ads"]:
          Step 2c-i  – Policy-check this ad copy
          Step 2c-ii – Create Ad Creative
          Step 2c-iii – Create Ad (link AdSet + Creative)

Also handles:
  - User ownership validation
  - Per-ad policy validation (via ad_copy_validator)
  - Idempotency (prevent double-publish within the same minute)
  - Structured error/partial-success responses per stage
  - Full audit logging to campaign_publish_log
"""

import hashlib
import logging
import json
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from models.meta.ad_accounts import MetaAdAccount
from models.meta.campaign_creation import (
    CampaignPublishLog,
    PolicyViolationLog,
    PolicyDecision,
    PublishStatus,
    PublishSource,
)
from models.meta.whatsapp import WhatsAppWelcomeTemplate
from services.meta.meta_api import MetaAdsService, MetaAPIError
from services.policy_guard.ad_copy_validator import evaluate_ad_policy
from services.screenshot_service import capture_landing_page_screenshot
from utils.currency import get_currency_multiplier

log = logging.getLogger("campaign_publisher")


# ---------------------------------------------------------------------------
# Helper: Build idempotency key
# ---------------------------------------------------------------------------

def _build_idempotency_key(user_id: int, campaign_name: str) -> str:
    """
    SHA-256 of (user_id + campaign_name + current-minute-UTC).
    Truncated to 64 chars. Prevents duplicate submissions within same minute.
    """
    minute_stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M")
    raw = f"{user_id}:{campaign_name}:{minute_stamp}"
    return hashlib.sha256(raw.encode()).hexdigest()[:64]


# ---------------------------------------------------------------------------
# Helper: Fetch user's ad account + access token
# ---------------------------------------------------------------------------

async def _get_ad_account(
    db: AsyncSession,
    user_id: int,
    fb_account_id: str,
) -> Optional[MetaAdAccount]:
    result = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == fb_account_id,
            MetaAdAccount.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


# ---------------------------------------------------------------------------
# Helper: Log policy evaluation to DB
# ---------------------------------------------------------------------------

async def _log_policy_check(
    db: AsyncSession,
    user_id: int,
    ad_account_db_id: int,
    payload: Dict[str, Any],
    policy_result: Dict[str, Any],
) -> PolicyViolationLog:
    ad_copy = payload.get("ad_copy", {}) or {}
    combined_copy = " | ".join([
        ad_copy.get("primary_text", ""),
        ad_copy.get("headline", ""),
        ad_copy.get("description", ""),
    ])
    decision_map = {
        "ALLOWED":    PolicyDecision.ALLOWED,
        "RESTRICTED": PolicyDecision.RESTRICTED,
        "REJECTED":   PolicyDecision.REJECTED,
    }
    log_entry = PolicyViolationLog(
        user_id=user_id,
        ad_account_id=ad_account_db_id,
        ad_copy_text=combined_copy[:2000],
        targeting_json=payload.get("targeting"),
        destination_url=(payload.get("creative") or {}).get("destination_url"),
        decision=decision_map.get(policy_result["status"], PolicyDecision.ALLOWED),
        violations=policy_result["violations"],
    )
    db.add(log_entry)
    await db.flush()
    return log_entry


# ---------------------------------------------------------------------------
# Helper: Build a minimal policy-check payload from a single ad dict
# ---------------------------------------------------------------------------

def _build_policy_payload(
    campaign_payload: Dict[str, Any],
    ad_set: Dict[str, Any],
    ad: Dict[str, Any],
) -> Dict[str, Any]:
    """Roll up campaign + ad set + ad fields into the shape evaluate_ad_policy expects."""
    return {
        "campaign_name": campaign_payload.get("campaign_name", ""),
        "objective":     campaign_payload.get("objective", "OUTCOME_TRAFFIC"),
        "daily_budget":  ad_set.get("daily_budget", 1000),
        "targeting":     ad_set.get("targeting", {"age_min": 18, "age_max": 65}),
        "ad_copy":       ad.get("ad_copy", {}),
        "creative":      ad.get("creative", {"destination_url": "https://example.com"}),
    }


# ---------------------------------------------------------------------------
# Helper: Transform user-friendly targeting to Meta-required format
# ---------------------------------------------------------------------------

_DEFAULT_CITY_RADIUS = 25
_DEFAULT_DISTANCE_UNIT = "kilometer"


async def _resolve_geo_locations(
    raw_geo: Dict[str, Any],
    meta: "MetaAdsService",
    ad_account_id: str,
    access_token: str,
) -> Dict[str, Any]:
    """
    Take a raw geo_locations dict (as produced by the AI generator) and return
    a copy where every entry in 'cities' that only has a plain 'name' field is
    resolved to Meta's required format: {"key": "<numeric>", "radius": N,
    "distance_unit": "kilometer"}.

    Entries that already have a numeric 'key' are passed through unchanged.
    If the Targeting Search API returns no result for a city name, that city
    is dropped and a warning is logged (sending a name-only entry would cause
    Meta to reject the whole Ad Set with Code 100).
    """
    resolved = dict(raw_geo)  # shallow copy — we'll replace 'cities' only
    raw_cities = raw_geo.get("cities", [])

    resolved_cities = []
    for city_entry in raw_cities:
        # Already in correct Meta format — pass through
        if city_entry.get("key"):
            resolved_cities.append(city_entry)
            continue

        city_name = city_entry.get("name", "").strip()
        if not city_name:
            log.warning("[GEO] Skipping city entry with no 'name' or 'key': %s", city_entry)
            continue

        log.info("[GEO] City '%s' has no Meta key — querying Targeting Search API", city_name)
        geo_result = await meta.search_geo_location(
            ad_account_id=ad_account_id,
            access_token=access_token,
            query=city_name,
            location_type="city",
        )

        if geo_result and geo_result.get("key"):
            resolved_cities.append({
                "key":           geo_result["key"],
                "radius":        city_entry.get("radius", _DEFAULT_CITY_RADIUS),
                "distance_unit": city_entry.get("distance_unit", _DEFAULT_DISTANCE_UNIT),
            })
        else:
            log.warning(
                "[GEO] Could not resolve city '%s' to a Meta key — skipping to avoid "
                "Code 100 rejection. Check the city name or add the key manually.",
                city_name,
            )

    if resolved_cities:
        resolved["cities"] = resolved_cities
        # If we have specific cities, remove countries to prevent Meta API overlapping locations error (sub_code 1487756)
        if "countries" in resolved:
            log.info("[GEO] Removing 'countries' from geo_locations because specific cities are targeted")
            resolved.pop("countries")
    else:
        # All cities failed resolution; remove 'cities' key so Meta doesn't see an empty list
        resolved.pop("cities", None)

    # Resolve Zips/Pincodes
    raw_zips = raw_geo.get("zips", [])
    if raw_zips:
        resolved_zips = []
        for zip_entry in raw_zips:
            if zip_entry.get("key"):
                resolved_zips.append(zip_entry)
                continue

            zip_name = zip_entry.get("name", "").strip()
            if not zip_name:
                continue

            log.info("[GEO] Zip '%s' has no Meta key — querying Targeting Search API", zip_name)
            geo_result = await meta.search_geo_location(
                ad_account_id=ad_account_id,
                access_token=access_token,
                query=zip_name,
                location_type="zip",
            )

            if geo_result and geo_result.get("key"):
                resolved_zips.append({
                    "key": geo_result["key"]
                })
            else:
                log.warning("[GEO] Could not resolve zip '%s' to a Meta key.", zip_name)

        if resolved_zips:
            resolved["zips"] = resolved_zips
            if "countries" in resolved:
                log.info("[GEO] Removing 'countries' from geo_locations because specific zips are targeted")
                resolved.pop("countries")
        else:
            resolved.pop("zips", None)

    # Resolve Custom Locations (Lat/Lng)
    raw_custom = raw_geo.get("custom_locations", [])
    if raw_custom:
        # Meta accepts custom_locations natively if lat/lng are provided.
        # Just ensure 'countries' is removed to prevent overlap errors.
        if "countries" in resolved:
            log.info("[GEO] Removing 'countries' from geo_locations because custom_locations (lat/lng) are targeted")
            resolved.pop("countries")

    return resolved


async def _resolve_interests(
    raw_interests: List[Dict[str, Any]],
    meta: "MetaAdsService",
    ad_account_id: str,
    access_token: str,
) -> List[Dict[str, Any]]:
    """
    Resolve plain-name interest entries (e.g. {"name": "Digital Marketing"})
    to the format Meta requires in flexible_spec.interests:
        {"id": "6003139266461", "name": "Digital Marketing"}

    Interests that already have a numeric 'id' are passed through unchanged.
    Interests that cannot be resolved are dropped with a warning — sending
    name-only entries causes Meta Code 100 Type Mismatch errors.
    """
    resolved_interests = []
    for interest in raw_interests:
        # Already has an ID — pass through
        if interest.get("id"):
            resolved_interests.append(interest)
            continue

        interest_name = interest.get("name", "").strip()
        if not interest_name:
            log.warning("[INTEREST] Skipping interest entry with no 'name' or 'id': %s", interest)
            continue

        log.info("[INTEREST] '%s' has no id — querying Targeting Search API", interest_name)
        result = await meta.search_interest(
            ad_account_id=ad_account_id,
            access_token=access_token,
            query=interest_name,
        )

        if result and result.get("id"):
            resolved_interests.append({
                "id":   result["id"],
                "name": result.get("name", interest_name),
            })
        else:
            log.warning(
                "[INTEREST] Could not resolve '%s' to a Meta interest id — "
                "skipping to avoid Code 100 Type Mismatch.",
                interest_name,
            )

    return resolved_interests


async def _build_meta_targeting(
    raw_targeting: Dict[str, Any],
    objective: str,
    meta: "MetaAdsService",
    ad_account_id: str,
    access_token: str,
) -> Dict[str, Any]:
    meta_targeting: Dict[str, Any] = {}


    if "age_min" in raw_targeting:
        meta_targeting["age_min"] = raw_targeting["age_min"]
    if "age_max" in raw_targeting:
        meta_targeting["age_max"] = raw_targeting["age_max"]

    geo_locations = raw_targeting.get("geo_locations")
    if not geo_locations:
        locations = raw_targeting.get("locations", [])
        if locations:
            geo_locations = {}
            countries = []
            cities = []
            regions = []
            zips = []
            custom_locations = []

            for loc in locations:
                loc_type = loc.get("type", "").lower()
                # 1. Coordinate / custom location (radius around lat/lng)
                if "latitude" in loc and "longitude" in loc:
                    custom_locations.append({
                        "latitude": float(loc["latitude"]),
                        "longitude": float(loc["longitude"]),
                        "radius": float(loc.get("radius", 10)),
                        "distance_unit": loc.get("distance_unit", "mile")
                    })
                # 2. City targeting (requires a key resolved from Meta)
                elif loc_type == "city" or "city" in loc or ("key" in loc and loc_type == "city"):
                    city_obj = {}
                    if loc.get("key"):
                        city_obj["key"] = str(loc["key"])
                    elif loc.get("name"):
                        city_obj["name"] = str(loc["name"])
                        if loc.get("country"):
                            city_obj["country"] = str(loc["country"])
                    if "radius" in loc:
                        city_obj["radius"] = float(loc.get("radius", 10))
                    if "distance_unit" in loc:
                        city_obj["distance_unit"] = loc.get("distance_unit", "mile")
                    
                    if city_obj:
                        cities.append(city_obj)
                # 3. Region targeting
                elif loc_type == "region" or "region" in loc:
                    if loc.get("key"):
                        regions.append({"key": str(loc["key"])})
                    elif loc.get("name"):
                        regions.append({"name": str(loc["name"])})
                # 4. Zip code targeting
                elif loc_type == "zip" or "zip" in loc:
                    if loc.get("key"):
                        zips.append({"key": str(loc["key"])})
                    elif loc.get("name"):
                        zips.append({"name": str(loc["name"])})
                # 5. Country targeting (default)
                else:
                    country_val = loc.get("key") or loc.get("country_code") or loc.get("country") or loc.get("name")
                    if country_val:
                        countries.append(country_val)

            if countries:
                geo_locations["countries"] = countries
            if cities:
                geo_locations["cities"] = cities
            if regions:
                geo_locations["regions"] = regions
            if zips:
                geo_locations["zips"] = zips
            if custom_locations:
                geo_locations["custom_locations"] = custom_locations

    if geo_locations:
        # Resolve any city entries that are missing a numeric Meta key
        resolved_geo = await _resolve_geo_locations(
            raw_geo=geo_locations,
            meta=meta,
            ad_account_id=ad_account_id,
            access_token=access_token,
        )
        meta_targeting["geo_locations"] = resolved_geo

    # Custom Audience — for Warm / Hot funnel stages
    # If a custom_audience_id is set, attach it and skip interest targeting
    custom_audience_id = raw_targeting.get("custom_audience_id")
    if custom_audience_id and str(custom_audience_id).strip() and str(custom_audience_id).strip().lower() != "none":
        custom_audience_id = str(custom_audience_id).strip()
        meta_targeting["custom_audiences"] = [{"id": custom_audience_id}]
        log.info(f"[TARGETING] Using custom audience: {custom_audience_id}")
    else:
        # Resolve plain-name interests → {id, name} before building flexible_spec.
        # Meta requires a numeric id; sending only name causes Code 100 Type Mismatch.
        interests = raw_targeting.get("interests", [])
        if interests:
            resolved_interests = await _resolve_interests(
                raw_interests=interests,
                meta=meta,
                ad_account_id=ad_account_id,
                access_token=access_token,
            )
            if resolved_interests:
                meta_targeting["flexible_spec"] = [{"interests": resolved_interests}]
            else:
                log.warning(
                    "[TARGETING] All interests failed resolution — flexible_spec omitted "
                    "to avoid Code 100 rejection."
                )

    # Pass through any other Meta-specific targeting keys directly
    skip_keys = {"age_min", "age_max", "locations", "location", "interests", "geo_locations", "custom_audience_id"}
    for key in raw_targeting:
        if key not in skip_keys:
            val = raw_targeting[key]
            # Sanitize list of dicts for audiences (strip empty IDs)
            if key in ("custom_audiences", "excluded_custom_audiences") and isinstance(val, list):
                val = [
                    a for a in val 
                    if isinstance(a, dict) 
                    and str(a.get("id", "")).strip() 
                    and str(a.get("id", "")).strip().lower() != "none"
                ]
                # If after stripping it's empty, do not add it at all to prevent API errors
                if not val:
                    continue
            meta_targeting[key] = val

    if "targeting_automation" not in meta_targeting:
        meta_targeting["targeting_automation"] = {
            "advantage_audience": raw_targeting.get("advantage_audience", 0)
        }

    return meta_targeting



# ---------------------------------------------------------------------------
# Main Publisher — Multi-Variant
# ---------------------------------------------------------------------------

OBJECTIVE_DEFAULTS = {
    "OUTCOME_TRAFFIC":       {"optimization_goal": "LINK_CLICKS",         "billing_event": "IMPRESSIONS"},
    "OUTCOME_LEADS":         {"optimization_goal": "LEAD_GENERATION",     "billing_event": "IMPRESSIONS"},
    "OUTCOME_AWARENESS":     {"optimization_goal": "REACH",               "billing_event": "IMPRESSIONS"},
    "OUTCOME_SALES":         {"optimization_goal": "OFFSITE_CONVERSIONS", "billing_event": "IMPRESSIONS"},
    "OUTCOME_ENGAGEMENT":    {"optimization_goal": "POST_ENGAGEMENT",     "billing_event": "IMPRESSIONS"},
    "OUTCOME_APP_PROMOTION": {"optimization_goal": "APP_INSTALLS",        "billing_event": "IMPRESSIONS"},
}

# Objectives that require page_id in promoted_object (NOT Sales — that needs pixel_id)
NEEDS_PAGE_PROMOTED_OBJECT = {"OUTCOME_LEADS", "OUTCOME_ENGAGEMENT"}

# URL patterns that indicate we cannot install a Meta Pixel — auto-downgrade to OUTCOME_TRAFFIC
AFFILIATE_URL_PATTERNS = (
    "amazon.",
    "amzn.",
    "flipkart.",
    "myntra.",
    "snapdeal.",
    "affiliate",
    "clickbank.",
    "shareasale.",
    "cj.com",
)


def _resolve_objective(requested_objective: str, destination_url: str, pixel_id: str = "") -> str:
    """
    If the destination URL is an affiliate / third-party marketplace link,
    Meta Pixel cannot be installed there so OUTCOME_SALES is impossible.
    Also, if NO pixel_id is provided, OUTCOME_SALES will fail.
    Auto-downgrade to OUTCOME_TRAFFIC in these cases.
    """
    if requested_objective == "OUTCOME_SALES":
        # 1. URL Pattern Check
        url_lower = (destination_url or "").lower()
        if any(pattern in url_lower for pattern in AFFILIATE_URL_PATTERNS):
            log.warning(
                f"[PUBLISH] OUTCOME_SALES requested but URL '{destination_url}' looks like an "
                "affiliate/marketplace link (no Pixel possible). Auto-downgrading to OUTCOME_TRAFFIC."
            )
            return "OUTCOME_TRAFFIC"

        # 2. Pixel Availability Check
        if not pixel_id:
            log.warning(
                "[PUBLISH] OUTCOME_SALES requested but no pixel_id provided. "
                "Auto-downgrading to OUTCOME_TRAFFIC to prevent delivery error."
            )
            return "OUTCOME_TRAFFIC"

    return requested_objective


def _build_promoted_object(
    objective: str,
    page_id: str,
    pixel_id: str,
    payload: Dict[str, Any],
    destination_type: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Build the correct promoted_object for each objective type.

    Meta rules:
      OUTCOME_SALES        → pixel_id + custom_event_type (PURCHASE)
      OUTCOME_LEADS        → pixel_id + custom_event_type (LEAD) if pixel exists, else page_id
      OUTCOME_ENGAGEMENT   → page_id
      OUTCOME_APP_PROMOTION→ application_id (+ object_store_url recommended)
      Others               → None
    """
    if objective == "OUTCOME_SALES":
        if not pixel_id:
            return None  # Warning logged by caller
        return {
            "pixel_id":          pixel_id,
            "custom_event_type": "PURCHASE",
        }
    elif objective == "OUTCOME_LEADS":
        if pixel_id:
            return {
                "pixel_id":          pixel_id,
                "custom_event_type": "LEAD",
            }
        else:
            return {"page_id": page_id} if page_id else None
    elif objective in NEEDS_PAGE_PROMOTED_OBJECT:
        po = {"page_id": page_id} if page_id else {}
        if destination_type and "WEBSITE" in destination_type.upper() and pixel_id:
            po["pixel_id"] = pixel_id
            po["custom_event_type"] = "LEAD"
        return po if po else None
    elif objective == "OUTCOME_APP_PROMOTION":
        application_id = payload.get("application_id", "")
        if application_id:
            obj = {"application_id": application_id}
            if payload.get("object_store_url"):
                obj["object_store_url"] = payload["object_store_url"]
        return None
    return None


def _remove_null_bytes(obj: Any) -> Any:
    """
    Recursively strips null bytes (\x00) from strings inside nested dictionaries/lists.
    PostgreSQL JSONB columns reject null bytes, causing UntranslatableCharacter errors.
    """
    if isinstance(obj, str):
        return obj.replace('\x00', '')
    elif isinstance(obj, dict):
        return {k: _remove_null_bytes(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_remove_null_bytes(item) for item in obj]
    return obj


async def publish_campaign(
    payload: Dict[str, Any],
    db: AsyncSession,
    user_id: int,
    source: PublishSource = PublishSource.MANUAL,
    ai_generated_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Full multi-variant publish flow.

    Args:
        payload:             Validated campaign payload (with nested ad_sets list).
        db:                  Async SQLAlchemy session.
        user_id:             Authenticated user's DB id.
        source:              PublishSource enum.
        ai_generated_params: Original AI-suggested params (for audit log).

    Returns:
        {
          "status": "success" | "partial_success" | "rejected" | "error",
          "campaign_id": "...",
          "ad_sets": [
            {
              "adset_id": "...",
              "strategy_label": "...",
              "ads": [
                { "ad_id": "...", "creative_id": "...", "ad_name": "...", "status": "success"|"rejected"|"error", ... }
              ]
            }
          ],
          "summary": { "total_adsets": N, "total_ads": M, "successful_ads": K, "rejected_ads": J }
        }
    """
    payload = _remove_null_bytes(payload)
    if ai_generated_params is not None:
        ai_generated_params = _remove_null_bytes(ai_generated_params)

    fb_account_id = payload.get("ad_account_id", "")
    campaign_name = payload.get("campaign_name", "")

    # ------------------------------------------------------------------
    # 1. Ownership validation
    # ------------------------------------------------------------------
    ad_account = await _get_ad_account(db, user_id, fb_account_id)
    if not ad_account:
        log.warning(f"[PUBLISH] Ownership check FAILED: user {user_id} + account {fb_account_id}")
        return {
            "status":     "error",
            "stage":      "ownership_check",
            "meta_error": f"Ad account '{fb_account_id}' not found or does not belong to user {user_id}.",
        }

    access_token     = ad_account.access_token
    ad_account_db_id = ad_account.id

    # ------------------------------------------------------------------
    # 2. Idempotency check
    # ------------------------------------------------------------------
    idem_key = _build_idempotency_key(user_id, campaign_name)
    existing = await db.execute(
        select(CampaignPublishLog).where(
            CampaignPublishLog.idempotency_key == idem_key
        )
    )
    existing_log = existing.scalar_one_or_none()

    if existing_log:
        if existing_log.status == PublishStatus.SUCCESS:
            log.info(f"[PUBLISH] Idempotency hit (SUCCESS) — returning existing result (log_id={existing_log.id})")
            return {
                "status":      "success",
                "campaign_id": existing_log.fb_campaign_id,
                "duplicate":   True,
            }
        elif existing_log.status == PublishStatus.PUBLISHING:
            log.warning(f"[PUBLISH] Idempotency hit (PUBLISHING) — campaign is already being processed (log_id={existing_log.id})")
            return {
                "status": "error",
                "stage":  "idempotency_check",
                "meta_error": "This campaign is already being published. Please wait a moment.",
            }
        
        # If it was FAILED, we allow a retry by reusing the same log record
        log.info(f"[PUBLISH] Idempotency hit (FAILED) — retrying previous failed attempt (log_id={existing_log.id})")
        publish_log = existing_log
        publish_log.status = PublishStatus.PUBLISHING
        publish_log.finished_at = None
        publish_log.meta_error_json = None
        publish_log.source = source
        publish_log.ai_generated_params = ai_generated_params
        publish_log.user_edited_params = payload
        publish_log.final_published_params = payload
    else:
        # 3. Create NEW publish log record (PUBLISHING)
        publish_log = CampaignPublishLog(
            user_id=user_id,
            ad_account_id=ad_account_db_id,
            idempotency_key=idem_key,
            source=source,
            ai_generated_params=ai_generated_params,
            user_edited_params=payload,
            final_published_params=payload,
            status=PublishStatus.PUBLISHING,
        )
        db.add(publish_log)

    await db.flush()
    log.info(f"[PUBLISH] Proceeding with publish (publish_log_id={publish_log.id})")

    meta = MetaAdsService()

    # ------------------------------------------------------------------
    # Auto-detect affiliate/marketplace destination URLs and downgrade
    # OUTCOME_SALES → OUTCOME_TRAFFIC (cannot install Meta Pixel there)
    # ------------------------------------------------------------------
    first_destination_url = ""
    for _as in payload.get("ad_sets", []):
        for _ad in _as.get("ads", []):
            first_destination_url = _ad.get("creative", {}).get("destination_url", "")
            if first_destination_url:
                break
        if first_destination_url:
            break

    objective = _resolve_objective(
        payload.get("objective", "OUTCOME_TRAFFIC"),
        first_destination_url,
        payload.get("pixel_id", ""),
    )
    # Persist the (possibly overridden) objective back into payload so it flows
    # correctly through campaign creation
    payload["objective"] = objective

    defaults  = OBJECTIVE_DEFAULTS.get(objective, OBJECTIVE_DEFAULTS["OUTCOME_TRAFFIC"])

    # ------------------------------------------------------------------
    # 4. Resolve page_id once (re-used across all ad sets)
    # ------------------------------------------------------------------
    page_id = payload.get("page_id", "")
    if not page_id:
        try:
            pages = await meta.get_facebook_pages(access_token)
            if pages:
                page_id = pages[0].get("id", "")
                log.info(f"[PUBLISH] Resolved page_id={page_id} from first FB page")
        except Exception as e:
            log.warning(f"[PUBLISH] Could not resolve page_id: {e}")

    # ------------------------------------------------------------------
    # 5. Create the Campaign (once)
    # ------------------------------------------------------------------
    try:
        camp_result = await meta.create_campaign(
            ad_account_id=fb_account_id,
            access_token=access_token,
            campaign_params=payload,
        )
        fb_campaign_id = camp_result.get("id")
        publish_log.fb_campaign_id = fb_campaign_id
        log.info(f"[PUBLISH] ✅ Campaign created: {fb_campaign_id}")
    except Exception as e:
        publish_log.status = PublishStatus.FAILED
        publish_log.failed_stage = "campaign_creation"
        publish_log.meta_error_json = {"message": str(e)}
        publish_log.finished_at = datetime.now(timezone.utc)
        await db.commit()
        return {"status": "error", "stage": "campaign_creation", "meta_error": str(e)}

    # ------------------------------------------------------------------
    # 5.5. Budget Redistribution (Proportional Scaling)
    # ------------------------------------------------------------------
    total_overall_budget = payload.get("total_overall_budget")
    duration_days        = payload.get("duration_days")

    if total_overall_budget and duration_days:
        try:
            target_daily_total = float(total_overall_budget) / float(duration_days)
            ad_sets_data = payload.get("ad_sets", [])
            current_daily_sum = sum(float(aset.get("daily_budget", 0)) for aset in ad_sets_data)

            if current_daily_sum > 0:
                scale_factor = target_daily_total / current_daily_sum
                if abs(scale_factor - 1.0) > 0.001:
                    log.info(
                        f"[PUBLISH] Scaling {len(ad_sets_data)} ad sets by {scale_factor:.4f} "
                        f"to reach {target_daily_total:.2f}/day (Total {total_overall_budget} over {duration_days} days)"
                    )
                    for aset in ad_sets_data:
                        aset["daily_budget"] = round(float(aset.get("daily_budget", 0)) * scale_factor, 2)
        except Exception as e:
            log.warning(f"[PUBLISH] Budget redistribution failed: {e}")

    # ------------------------------------------------------------------
    # 6. Loop over Ad Sets → Ads
    # ------------------------------------------------------------------
    ad_sets_result: List[Dict[str, Any]] = []
    ad_sets_data = payload.get("ad_sets", [])
    total_ads      = 0
    successful_ads = 0
    rejected_ads   = 0

    for adset_index, ad_set in enumerate(ad_sets_data):
        adset_id_requested = ad_set.get("adset_id")  # for reuse case
        adset_name     = ad_set.get("adset_name", f"{campaign_name} - Ad Set {adset_index + 1}")
        strategy_label = ad_set.get("strategy_label", "")
        # Copy to avoid mutating original dictionary if reused
        raw_targeting  = dict(ad_set.get("targeting", {}))
        
        # Convert major units (Rupees/Dollars) to minor units (Paise/Cents) for Meta API
        currency_code  = payload.get("currency", "USD")
        multiplier     = get_currency_multiplier(currency_code)
        adset_budget_major = ad_set.get("daily_budget", 10.0)
        adset_budget_units = int(float(adset_budget_major) * multiplier)

        meta_targeting = await _build_meta_targeting(
            raw_targeting, objective,
            meta=meta,
            ad_account_id=fb_account_id,
            access_token=access_token,
        )

        if objective == "OUTCOME_APP_PROMOTION" and "user_os" not in meta_targeting:
            store_url = (payload.get("object_store_url") or "").lower()
            if "play.google.com" in store_url:
                meta_targeting["user_os"] = ["Android"]
                log.info("[PUBLISH] Auto-injected Android user_os targeting for App Promotion")
            elif "apple.com" in store_url:
                meta_targeting["user_os"] = ["iOS"]
                log.info("[PUBLISH] Auto-injected iOS user_os targeting for App Promotion")

        # Determine dynamic optimization goal for leads if pixel_id exists
        pixel_id = payload.get("pixel_id", "")
        opt_goal = defaults["optimization_goal"]
        if objective == "OUTCOME_LEADS" and pixel_id:
            opt_goal = "OFFSITE_CONVERSIONS"

        # Always derive optimization_goal + billing_event from OBJECTIVE_DEFAULTS;
        # never trust stale keys stored at top level of payload from a previous run.
        adset_payload = {
            **payload,
            "fb_campaign_id":    fb_campaign_id,
            "adset_name":        adset_name,
            "daily_budget":      adset_budget_units,
            "targeting":         meta_targeting,
            "optimization_goal": opt_goal,
            "billing_event":     defaults["billing_event"],
        }
        
        # Inject end_time based on duration_days if an end_time isn't explicitly provided
        if not adset_payload.get("end_time") and payload.get("duration_days"):
            try:
                duration_days_float = float(payload.get("duration_days"))
                # Meta strictly requires daily-budget campaigns to run for > 24 hours.
                # Padding by 1 hour to ensure network/clock delays don't cause it to be < 24h
                end_time_dt = datetime.now(timezone.utc) + timedelta(days=duration_days_float, hours=1)
                adset_payload["end_time"] = end_time_dt.isoformat()
            except (ValueError, TypeError):
                log.warning("[PUBLISH] Invalid duration_days value. Could not calculate end_time.")

        # Inject frequency caps if provided
        freq_specs = ad_set.get("frequency_control_specs")
        if freq_specs:
            adset_payload["frequency_control_specs"] = freq_specs

        # Handle destination type (for Messenger, WhatsApp, Calls, etc)
        destination_type = ad_set.get("destination_type") or payload.get("destination_type")
        if destination_type:
            adset_payload["destination_type"] = destination_type

        # --- promoted_object: objective-specific builder ---
        pixel_id = payload.get("pixel_id", "")
        promoted = _build_promoted_object(objective, page_id, pixel_id, payload, destination_type)
        if promoted:
            adset_payload["promoted_object"] = promoted
        elif objective == "OUTCOME_SALES" and not pixel_id:
            log.warning(
                "[PUBLISH] OUTCOME_SALES campaign has no pixel_id — "
                "AdSet promoted_object omitted. Meta will likely reject this AdSet."
            )

        # Create Ad Set — with automatic interest-strip retry
        # If Meta rejects due to invalid interest IDs (subcode 1487079), we remove
        # flexible_spec and retry once so the ad set still gets created.
        _INTEREST_INVALID_SUBCODE = 1487079   # integer, matches MetaAPIError.sub_code
        try:
            adset_result = await meta.create_ad_set(
                ad_account_id=fb_account_id,
                access_token=access_token,
                adset_params=adset_payload,
            )
            fb_adset_id = adset_result.get("id")
            # Store first adset id for backward-compat on publish_log
            if adset_index == 0:
                publish_log.fb_adset_id = fb_adset_id
            log.info(f"[PUBLISH] ✅ Ad Set {adset_index + 1} '{adset_name}' created: {fb_adset_id}")
        except Exception as e:
            err_str = str(e)
            # Retry without interests if Meta rejects the interest IDs.
            # MetaAPIError.sub_code carries the numeric subcode from the API response.
            is_invalid_interest = (
                isinstance(e, MetaAPIError)
                and e.sub_code == _INTEREST_INVALID_SUBCODE
            )
            if is_invalid_interest:
                log.warning(
                    f"[PUBLISH] Ad Set {adset_index + 1}: invalid interest IDs detected "
                    f"(sub_code={_INTEREST_INVALID_SUBCODE}) — retrying WITHOUT flexible_spec"
                )
                retry_targeting = {k: v for k, v in meta_targeting.items() if k != "flexible_spec"}
                retry_payload = {**adset_payload, "targeting": retry_targeting}
                try:
                    adset_result = await meta.create_ad_set(
                        ad_account_id=fb_account_id,
                        access_token=access_token,
                        adset_params=retry_payload,
                    )
                    fb_adset_id = adset_result.get("id")
                    if adset_index == 0:
                        publish_log.fb_adset_id = fb_adset_id
                    log.info(
                        f"[PUBLISH] ✅ Ad Set {adset_index + 1} '{adset_name}' created (no interests): {fb_adset_id}"
                    )
                except Exception as retry_e:
                    log.error(f"[PUBLISH] ❌ Ad Set {adset_index + 1} retry also failed: {retry_e}")
                    ad_sets_result.append({
                        "adset_index":    adset_index,
                        "adset_name":     adset_name,
                        "strategy_label": strategy_label,
                        "status":         "error",
                        "meta_error":     str(retry_e),
                        "ads":            [],
                    })
                    continue
            else:
                log.error(f"[PUBLISH] ❌ Ad Set {adset_index + 1} failed: {e}")
                ad_sets_result.append({
                    "adset_index":    adset_index,
                    "adset_name":     adset_name,
                    "strategy_label": strategy_label,
                    "status":         "error",
                    "meta_error":     err_str,
                    "ads":            [],
                })
                continue  # Move on to next ad set

        # --- Loop over Ads within this Ad Set ---
        ads_result: List[Dict[str, Any]] = []
        for ad_index, ad in enumerate(ad_set.get("ads", [])):
            total_ads += 1
            ad_name    = ad.get("ad_name", f"Ad {ad_index + 1}")
            ad_copy    = ad.get("ad_copy", {})
            creative   = ad.get("creative", {})
            copy_angle = ad.get("copy_angle", "")

            # Per-ad policy check
            policy_payload = _build_policy_payload(payload, ad_set, ad)
            policy_result  = evaluate_ad_policy(policy_payload)
            await _log_policy_check(db, user_id, ad_account_db_id, policy_payload, policy_result)

            if policy_result["status"] == "REJECTED":
                first_error = next(
                    (v["message"] for v in policy_result["violations"] if v["severity"] == "ERROR"),
                    "Meta policy violation detected.",
                )
                log.warning(f"[PUBLISH] Ad '{ad_name}' REJECTED by policy: {first_error}")
                rejected_ads += 1
                ads_result.append({
                    "ad_index":  ad_index,
                    "ad_name":   ad_name,
                    "copy_angle": copy_angle,
                    "status":    "rejected",
                    "reason":    first_error,
                    "violations": policy_result["violations"],
                })
                continue

            # Check for WhatsApp Chat Builder Template ID and build JSON payload
            if creative.get("whatsapp_template_id"):
                wa_temp_id = creative["whatsapp_template_id"]
                result = await db.execute(select(WhatsAppWelcomeTemplate).where(WhatsAppWelcomeTemplate.id == wa_temp_id))
                wa_template = result.scalar_one_or_none()
                if wa_template:
                    welcome_json = {"message": {"text": wa_template.welcome_text}}
                    if wa_template.faqs:
                        quick_replies = []
                        for i, faq in enumerate(wa_template.faqs):
                            quick_replies.append({
                                "content_type": "text",
                                "title": str(faq.get("question", ""))[:20],
                                "payload": f"FAQ_{wa_temp_id}_{i}"
                            })
                        welcome_json["quick_replies"] = quick_replies
                    
                    creative["page_welcome_message"] = json.dumps(welcome_json)

            # Create Ad Creative
            try:
                creative_payload = {
                    **payload,
                    "ad_copy":       ad_copy,
                    "creative":      creative,
                    "page_id":       page_id,
                    "objective":     objective,   # needed for CTA validation in meta_api
                    "creative_name": f"{campaign_name} - {adset_name} - {ad_name}",
                }
                creative_result = await meta.create_ad_creative(
                    ad_account_id=fb_account_id,
                    access_token=access_token,
                    creative_params=creative_payload,
                )
                fb_creative_id = creative_result.get("id")
                # Store first creative for backward-compat
                if adset_index == 0 and ad_index == 0:
                    publish_log.fb_creative_id = fb_creative_id
                log.info(f"[PUBLISH] ✅ Creative '{ad_name}' created: {fb_creative_id}")
            except Exception as e:
                log.error(f"[PUBLISH] ❌ Creative '{ad_name}' failed: {e}")
                ads_result.append({
                    "ad_index":   ad_index,
                    "ad_name":    ad_name,
                    "copy_angle": copy_angle,
                    "status":     "error",
                    "stage":      "creative_creation",
                    "meta_error": str(e),
                })
                continue

            # Create Ad
            try:
                ad_payload = {
                    "ad_name":        f"{adset_name} — {ad_name}",
                    "fb_adset_id":    fb_adset_id,
                    "fb_creative_id": fb_creative_id,
                }
                ad_result = await meta.create_ad(
                    ad_account_id=fb_account_id,
                    access_token=access_token,
                    ad_params=ad_payload,
                )
                fb_ad_id = ad_result.get("id")
                if adset_index == 0 and ad_index == 0:
                    publish_log.fb_ad_id = fb_ad_id
                log.info(f"[PUBLISH] ✅ Ad '{ad_name}' created: {fb_ad_id}")
                successful_ads += 1
                ads_result.append({
                    "ad_index":    ad_index,
                    "ad_name":     ad_name,
                    "copy_angle":  copy_angle,
                    "status":      "success",
                    "ad_id":       fb_ad_id,
                    "creative_id": fb_creative_id,
                })
            except Exception as e:
                log.error(f"[PUBLISH] ❌ Ad '{ad_name}' failed: {e}")
                ads_result.append({
                    "ad_index":   ad_index,
                    "ad_name":    ad_name,
                    "copy_angle": copy_angle,
                    "status":     "error",
                    "stage":      "ad_creation",
                    "meta_error": str(e),
                })

        ad_sets_result.append({
            "adset_index":    adset_index,
            "adset_id":       fb_adset_id,
            "adset_name":     adset_name,
            "strategy_label": strategy_label,
            "status":         "success",
            "ads":            ads_result,
        })

    # ------------------------------------------------------------------
    # 7. Capture landing page screenshot for the first destination URL found
    # ------------------------------------------------------------------
    first_url = ""
    for ad_set in ad_sets_data:
        for ad in ad_set.get("ads", []):
            first_url = ad.get("creative", {}).get("destination_url", "")
            if first_url:
                break
        if first_url:
            break

    landing_page_screenshot = None
    if first_url:
        try:
            landing_page_screenshot = await capture_landing_page_screenshot(first_url)
        except Exception as e:
            log.warning(f"[PUBLISH] Screenshot capture failed (non-blocking): {e}")

    # ------------------------------------------------------------------
    # 8. Commit final status
    # ------------------------------------------------------------------
    ai_rec = payload.get("ai_recommendation")
    overall_status = (
        "success"         if successful_ads > 0 and rejected_ads == 0
        else "partial_success" if successful_ads > 0
        else "error"
    )
    publish_log.status     = PublishStatus.SUCCESS if successful_ads > 0 else PublishStatus.FAILED
    publish_log.finished_at = datetime.now(timezone.utc)
    await db.commit()

    log.info(
        f"[PUBLISH] 🚀 Done! campaign={fb_campaign_id} | "
        f"ad_sets={len(ad_sets_result)} | "
        f"ads_ok={successful_ads} | ads_rejected={rejected_ads}"
    )

    return {
        "status":       overall_status,
        "campaign_id":  fb_campaign_id,
        "ad_sets":      ad_sets_result,
        "ai_recommendation": ai_rec,
        "landing_page_url": first_url or None,
        "landing_page_screenshot": landing_page_screenshot,
        "summary": {
            "total_adsets":   len(ad_sets_result),
            "total_ads":      total_ads,
            "successful_ads": successful_ads,
            "rejected_ads":   rejected_ads,
            "failed_ads":     total_ads - successful_ads - rejected_ads,
        },
    }


# ---------------------------------------------------------------------------
# Edit Campaign (Post-Audit Modification) — unchanged
# ---------------------------------------------------------------------------

async def edit_campaign(
    payload: Dict[str, Any],
    db: AsyncSession,
    user_id: int,
) -> Dict[str, Any]:
    """
    Apply audit-suggested changes to an existing campaign.

    Args:
        payload: {
            "ad_account_id": "act_XXX",
            "campaign_id":   "<fb_campaign_id>",   # optional
            "adset_id":      "<fb_adset_id>",       # optional
            "ad_id":         "<fb_ad_id>",          # optional
            "changes": { ... field updates ... }
        }

    Returns:
        { "status": "success", "updated": { "campaign": bool, "adset": bool, "ad": bool } }
        or { "status": "error", "stage": "...", "meta_error": "..." }
    """
    fb_account_id = payload.get("ad_account_id", "")

    ad_account = await _get_ad_account(db, user_id, fb_account_id)
    if not ad_account:
        return {
            "status": "error",
            "stage":  "ownership_check",
            "meta_error": f"Ad account '{fb_account_id}' not found or access denied.",
        }

    access_token = ad_account.access_token
    changes      = payload.get("changes", {})

    if "ad_copy" in changes:
        policy_check_payload = {
            "campaign_name": payload.get("campaign_name", "edited campaign"),
            "objective":     payload.get("objective", "OUTCOME_TRAFFIC"),
            "daily_budget":  changes.get("daily_budget", 1000),
            "targeting":     changes.get("targeting", {"age_min": 18, "age_max": 65}),
            "ad_copy":       changes.get("ad_copy", {}),
            "creative":      changes.get("creative", {"destination_url": "https://example.com"}),
        }
        policy_result = evaluate_ad_policy(policy_check_payload)
        if policy_result["status"] == "REJECTED":
            first_error = next(
                (v["message"] for v in policy_result["violations"] if v["severity"] == "ERROR"),
                "Policy violation.",
            )
            return {
                "status":     "rejected",
                "reason":     f"Updated ad copy violates Meta policy: {first_error}",
                "violations": policy_result["violations"],
            }

    meta = MetaAdsService()
    updated = {"campaign": False, "adset": False, "ad": False}

    # --- Campaign-level editable fields (expanded) ---
    CAMPAIGN_FIELDS = {
        "name", "status", "objective", "special_ad_categories",
        "daily_budget", "lifetime_budget", "bid_strategy", "spend_cap",
    }
    campaign_changes = {k: v for k, v in changes.items() if k in CAMPAIGN_FIELDS}

    # --- Ad Set-level editable fields (expanded) ---
    ADSET_FIELDS = {
        "name", "status", "daily_budget", "lifetime_budget", "targeting",
        "billing_event", "optimization_goal", "end_time",
        "bid_amount", "bid_strategy", "start_time",
        "adset_schedule", "pacing_type", "attribution_spec", "promoted_object",
    }
    adset_changes = {k: v for k, v in changes.items() if k in ADSET_FIELDS}

    # --- Ad-level editable fields (expanded) ---
    AD_FIELDS = {"name", "status", "tracking_specs"}
    ad_changes = {k: v for k, v in changes.items() if k in AD_FIELDS}

    # Transform budget fields (convert major units to minor units)
    currency_code = payload.get("currency") or "USD"
    multiplier = get_currency_multiplier(currency_code)

    for budget_field in ("daily_budget", "lifetime_budget", "spend_cap"):
        if budget_field in campaign_changes:
            campaign_changes[budget_field] = int(float(campaign_changes[budget_field]) * multiplier)

    for budget_field in ("daily_budget", "lifetime_budget", "bid_amount"):
        if budget_field in adset_changes:
            adset_changes[budget_field] = int(float(adset_changes[budget_field]) * multiplier)

    # Transform targeting if present
    if "targeting" in adset_changes:
        objective = payload.get("objective", "OUTCOME_TRAFFIC")
        # For edit_campaign we need the ad account + access token for geo resolution
        edit_fb_account_id = payload.get("ad_account_id", "")
        adset_changes["targeting"] = await _build_meta_targeting(
            adset_changes["targeting"], objective,
            meta=meta,
            ad_account_id=edit_fb_account_id,
            access_token=access_token,
        )

    try:
        if payload.get("campaign_id") and campaign_changes:
            await meta.update_campaign(payload["campaign_id"], access_token, campaign_changes)
            updated["campaign"] = True
    except Exception as e:
        return {"status": "error", "stage": "campaign_update", "meta_error": str(e)}

    try:
        if payload.get("adset_id") and adset_changes:
            await meta.update_ad_set(payload["adset_id"], access_token, adset_changes)
            updated["adset"] = True
    except Exception as e:
        return {"status": "error", "stage": "adset_update", "meta_error": str(e)}

    try:
        if payload.get("ad_id") and ad_changes:
            await meta.update_ad(payload["ad_id"], access_token, ad_changes)
            updated["ad"] = True
    except Exception as e:
        return {"status": "error", "stage": "ad_update", "meta_error": str(e)}

    log.info(f"[EDIT] Campaign edit complete. Updated: {updated}")
    return {"status": "success", "updated": updated}
