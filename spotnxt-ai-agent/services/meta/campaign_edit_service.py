# services/meta/campaign_edit_service.py
"""
Campaign Edit Service — Full Edit Orchestrator

Provides:
  1. EditValidator        — Validates which fields are editable per entity type
  2. CreativeSwapService  — Creates new creative + swaps onto existing ad
  3. edit_campaign_v2()   — Enhanced edit orchestrator with per-entity granular changes
  4. get_campaign_editable() — Fetches full campaign tree for pre-populating edit forms
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from models.meta.ad_accounts import MetaAdAccount
from models.meta.campaign_edit_log import CampaignEditLog
from services.meta.meta_api import MetaAdsService
from services.meta.campaign_publisher import _get_ad_account, _build_meta_targeting
from services.policy_guard.ad_copy_validator import evaluate_ad_policy
from utils.currency import get_currency_multiplier

log = logging.getLogger("campaign_edit_service")


# ---------------------------------------------------------------------------
# 1. Edit Validator
# ---------------------------------------------------------------------------

class EditValidator:
    """Validates edit requests against Meta API constraints."""

    CAMPAIGN_EDITABLE = {
        "name", "status", "daily_budget", "lifetime_budget",
        "bid_strategy", "spend_cap", "special_ad_categories",
    }
    CAMPAIGN_WARN_IMMUTABLE = {
        "objective",   # Cannot change after delivery
        "buying_type",  # Immutable always
    }

    ADSET_EDITABLE = {
        "name", "status", "daily_budget", "lifetime_budget",
        "bid_amount", "bid_strategy", "targeting",
        "optimization_goal", "billing_event",
        "start_time", "end_time", "promoted_object",
        "adset_schedule", "pacing_type", "attribution_spec",
    }

    AD_EDITABLE = {
        "name", "status", "creative", "tracking_specs",
    }

    @classmethod
    def validate_campaign(cls, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Returns {valid_updates, warnings, errors}."""
        return cls._validate(updates, cls.CAMPAIGN_EDITABLE, cls.CAMPAIGN_WARN_IMMUTABLE, "campaign")

    @classmethod
    def validate_adset(cls, updates: Dict[str, Any]) -> Dict[str, Any]:
        return cls._validate(updates, cls.ADSET_EDITABLE, set(), "adset")

    @classmethod
    def validate_ad(cls, updates: Dict[str, Any]) -> Dict[str, Any]:
        return cls._validate(updates, cls.AD_EDITABLE, set(), "ad")

    @classmethod
    def _validate(cls, updates: Dict, allowed: set, warn: set, entity: str) -> Dict[str, Any]:
        valid = {}
        warnings = []
        errors = []
        for key, val in updates.items():
            if key in allowed:
                valid[key] = val
            elif key in warn:
                warnings.append(
                    f"Field '{key}' on {entity} may be immutable after delivery. "
                    f"Meta may reject this change."
                )
                valid[key] = val  # Still attempt it
            else:
                errors.append(f"Field '{key}' is not editable on {entity}.")
        return {"valid_updates": valid, "warnings": warnings, "errors": errors}


# ---------------------------------------------------------------------------
# 2. Creative Swap Service
# ---------------------------------------------------------------------------

class CreativeSwapService:
    """
    Handles the immutable-creative workaround:
    1. Optionally upload new image/video
    2. Create a new AdCreative with updated copy/visuals
    3. PATCH the Ad to point to the new creative
    4. Return old_creative_id + new_creative_id for audit
    """

    def __init__(self, meta: MetaAdsService):
        self.meta = meta

    async def swap_creative(
        self,
        ad_account_id: str,
        access_token: str,
        ad_fb_id: str,
        ad_copy: Dict[str, Any],
        creative_params: Dict[str, Any],
        page_id: str,
        objective: str = "OUTCOME_TRAFFIC",
    ) -> Dict[str, Any]:
        """
        Create a new creative and swap it onto an existing ad.

        Args:
            ad_account_id: Meta ad account ID (act_XXX)
            access_token: Meta access token
            ad_fb_id: The ad to update
            ad_copy: {primary_text, headline, description}
            creative_params: {image_hash, video_id, destination_url, call_to_action}
            page_id: Facebook page ID
            objective: Campaign objective for CTA validation

        Returns:
            {status, old_creative_id, new_creative_id}
        """
        # 1. Fetch current ad to get old creative ID
        old_creative_id = None
        try:
            ad_details = await self.meta.get_ad_details(ad_fb_id, access_token)
            creative_data = ad_details.get("creative", {})
            old_creative_id = creative_data.get("id")
            log.info(f"[SWAP] Current creative on ad {ad_fb_id}: {old_creative_id}")
        except Exception as e:
            log.warning(f"[SWAP] Could not fetch current ad details: {e}")

        # 2. If no image_hash provided, try to carry forward from existing creative
        if not creative_params.get("image_hash") and not creative_params.get("video_id"):
            if old_creative_id:
                try:
                    old_creative = await self.meta.get_entity_details(
                        old_creative_id, access_token,
                        fields="id,object_story_spec"
                    )
                    oss = old_creative.get("object_story_spec", {})
                    link_data = oss.get("link_data", {})
                    video_data = oss.get("video_data", {})
                    if link_data.get("image_hash"):
                        creative_params["image_hash"] = link_data["image_hash"]
                    elif video_data.get("video_id"):
                        creative_params["video_id"] = video_data["video_id"]
                    log.info(f"[SWAP] Carried forward assets from old creative {old_creative_id}")
                except Exception as e:
                    log.warning(f"[SWAP] Could not fetch old creative assets: {e}")

        # 3. Create new creative
        creative_payload = {
            "ad_copy": ad_copy,
            "creative": creative_params,
            "page_id": page_id,
            "objective": objective,
            "creative_name": f"Edited Creative — {datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
        }

        try:
            result = await self.meta.create_ad_creative(
                ad_account_id=ad_account_id,
                access_token=access_token,
                creative_params=creative_payload,
            )
            new_creative_id = result.get("id")
            log.info(f"[SWAP] ✅ New creative created: {new_creative_id}")
        except Exception as e:
            log.error(f"[SWAP] ❌ Failed to create new creative: {e}")
            return {"status": "error", "stage": "creative_creation", "error": str(e)}

        # 4. Swap creative on the ad
        try:
            await self.meta.update_ad(
                ad_fb_id, access_token,
                updates={"creative": {"creative_id": new_creative_id}}
            )
            log.info(f"[SWAP] ✅ Ad {ad_fb_id} now using creative {new_creative_id}")
        except Exception as e:
            log.error(f"[SWAP] ❌ Failed to swap creative on ad: {e}")
            return {
                "status": "error", "stage": "creative_swap",
                "new_creative_id": new_creative_id, "error": str(e),
            }

        return {
            "status": "success",
            "ad_id": ad_fb_id,
            "old_creative_id": old_creative_id,
            "new_creative_id": new_creative_id,
        }


# ---------------------------------------------------------------------------
# 3. Fetch Full Campaign Tree (for edit form pre-population)
# ---------------------------------------------------------------------------

async def get_campaign_editable(
    campaign_fb_id: str,
    ad_account_id: str,
    access_token: str,
) -> Dict[str, Any]:
    """
    Fetch the complete current state of a campaign and all its children
    (ad sets, ads, creatives) from Meta's live API in 1 SINGLE CALL.
    
    Uses Field Expansion to prevent Rate Limits (N+1 query problem).
    """
    meta = MetaAdsService()

    # Define the massive nested fields string
    campaign_fields = "id,name,status,objective,special_ad_categories,daily_budget,lifetime_budget,buying_type,bid_strategy,spend_cap"
    adset_fields = "id,name,status,daily_budget,lifetime_budget,targeting,optimization_goal,billing_event,bid_strategy,bid_amount,start_time,end_time,promoted_object,adset_schedule,pacing_type,attribution_spec"
    creative_fields = "id,name,object_story_spec,thumbnail_url"
    ad_fields = f"id,name,status,adset_id,creative{{{creative_fields}}}"
    
    # Combine into a single graph request using .limit(100) to grab children
    # We include 'ARCHIVED' and parent-paused statuses so we don't miss entities
    statuses = "['ACTIVE','PAUSED','ARCHIVED','CAMPAIGN_PAUSED','ADSET_PAUSED','IN_PROCESS','WITH_ISSUES']"
    full_query = (
        f"{campaign_fields},"
        f"adsets.limit(100).effective_status({statuses}){{{adset_fields}}},"
        f"ads.limit(100).effective_status({statuses}){{{ad_fields}}}"
    )

    try:
        # Fetch the entire tree in exactly 1 HTTP call
        raw_data = await meta.get_entity_details(campaign_fb_id, access_token, fields=full_query)
    except Exception as e:
        log.error(f"[EDITABLE] Failed to fetch nested campaign tree: {e}")
        raise

    # 1. Extract Campaign base fields
    campaign = {k: v for k, v in raw_data.items() if k not in ("adsets", "ads")}

    # 2. Extract Ad Sets
    ad_sets_raw = raw_data.get("adsets", {}).get("data", [])

    # 3. Extract and Enrich Ads
    ads_raw = raw_data.get("ads", {}).get("data", [])
    ads_enriched = []
    
    for ad in ads_raw:
        ad_entry = {
            "id": ad.get("id"),
            "name": ad.get("name"),
            "status": ad.get("status"),
            "adset_id": ad.get("adset_id"),
            "creative": None,
        }
        
        creative_detail = ad.get("creative", {})
        if creative_detail and creative_detail.get("id"):
            try:
                oss = creative_detail.get("object_story_spec", {})
                link_data = oss.get("link_data", {})
                video_data = oss.get("video_data", {})

                ad_entry["creative"] = {
                    "id": creative_detail.get("id"),
                    "name": creative_detail.get("name"),
                    "primary_text": link_data.get("message") or video_data.get("message", ""),
                    "headline": link_data.get("name") or video_data.get("title", ""),
                    "description": link_data.get("description", ""),
                    "destination_url": link_data.get("link") or "",
                    "image_hash": link_data.get("image_hash", ""),
                    "image_url": link_data.get("picture") or creative_detail.get("thumbnail_url", ""),
                    "video_id": video_data.get("video_id", ""),
                    "call_to_action": _extract_cta(link_data) or _extract_cta(video_data),
                }
            except Exception as e:
                log.warning(f"[EDITABLE] Could not parse creative {creative_detail.get('id')}: {e}")
                ad_entry["creative"] = {"id": creative_detail.get("id"), "error": str(e)}

        ads_enriched.append(ad_entry)

    return {
        "campaign": campaign,
        "ad_sets": ad_sets_raw,
        "ads": ads_enriched,
    }


def _extract_cta(data: Dict) -> str:
    """Extract CTA type from link_data or video_data."""
    cta = data.get("call_to_action", {})
    if isinstance(cta, dict):
        return cta.get("type", "")
    return ""


# ---------------------------------------------------------------------------
# 4. Edit Orchestrator V2
# ---------------------------------------------------------------------------

async def edit_campaign_v2(
    payload: Dict[str, Any],
    db: AsyncSession,
    user_id: int,
) -> Dict[str, Any]:
    """
    Enhanced campaign edit flow with granular per-entity changes.

    Payload shape:
    {
        "user_id": 1,
        "ad_account_id": "act_123",
        "currency": "INR",
        "campaign_fb_id": "12345",       # for grouping in edit log
        "campaign_changes": {            # optional
            "campaign_id": "12345",
            "updates": {"name": "...", "status": "PAUSED", ...}
        },
        "adset_changes": [               # optional list
            {"adset_id": "67890", "updates": {"daily_budget": 500, ...}}
        ],
        "ad_changes": [                  # optional list
            {"ad_id": "11111", "updates": {"status": "PAUSED"}}
        ],
        "creative_swaps": [              # optional list
            {
                "ad_id": "11111",
                "page_id": "pg_789",
                "objective": "OUTCOME_TRAFFIC",
                "ad_copy": {"primary_text": "...", "headline": "..."},
                "creative": {"image_hash": "...", "destination_url": "...", "call_to_action": "SHOP_NOW"}
            }
        ]
    }

    Returns:
    {
        "status": "success" | "partial_success" | "error",
        "results": {
            "campaign": {...},
            "ad_sets": [...],
            "ads": [...],
            "creative_swaps": [...]
        },
        "warnings": [...],
        "edit_log_ids": [...]
    }
    """
    fb_account_id = payload.get("ad_account_id", "")
    currency_code = payload.get("currency", "USD")
    campaign_fb_id = payload.get("campaign_fb_id", "")

    # 1. Ownership validation
    ad_account = await _get_ad_account(db, user_id, fb_account_id)
    if not ad_account:
        return {
            "status": "error",
            "stage": "ownership_check",
            "meta_error": f"Ad account '{fb_account_id}' not found or access denied.",
        }
    access_token = ad_account.access_token

    meta = MetaAdsService()
    swap_service = CreativeSwapService(meta)
    multiplier = get_currency_multiplier(currency_code)

    results = {"campaign": None, "ad_sets": [], "ads": [], "creative_swaps": []}
    all_warnings: List[str] = []
    edit_log_ids: List[int] = []
    any_success = False
    any_failure = False

    # --- Helper: log an edit ---
    async def _log_edit(entity_type, entity_fb_id, field, old_val, new_val, status, error=None):
        entry = CampaignEditLog(
            user_id=user_id,
            entity_type=entity_type,
            entity_fb_id=entity_fb_id,
            field_name=field,
            old_value=old_val if not isinstance(old_val, str) else {"value": old_val},
            new_value=new_val if not isinstance(new_val, str) else {"value": new_val},
            status=status,
            error_message=error,
            ad_account_id=fb_account_id,
            campaign_fb_id=campaign_fb_id,
        )
        db.add(entry)
        await db.flush()
        edit_log_ids.append(entry.id)

    # ------------------------------------------------------------------
    # 2. Campaign-level changes
    # ------------------------------------------------------------------
    camp_changes = payload.get("campaign_changes")
    if camp_changes:
        camp_id = camp_changes.get("campaign_id", "")
        raw_updates = camp_changes.get("updates", {})
        validation = EditValidator.validate_campaign(raw_updates)
        all_warnings.extend(validation["warnings"])

        if validation["errors"]:
            results["campaign"] = {"status": "validation_error", "errors": validation["errors"]}
        elif validation["valid_updates"] and camp_id:
            updates = dict(validation["valid_updates"])

            # Transform CBO budgets to minor units
            for bfield in ("daily_budget", "lifetime_budget", "spend_cap"):
                if bfield in updates:
                    updates[bfield] = int(float(updates[bfield]) * multiplier)

            try:
                # Fetch old values for audit log
                old_vals = await meta.get_campaign_details(camp_id, access_token)
                await meta.update_campaign(camp_id, access_token, updates)
                any_success = True
                results["campaign"] = {"status": "success", "campaign_id": camp_id, "updated_fields": list(updates.keys())}
                for field, new_val in updates.items():
                    await _log_edit("campaign", camp_id, field, old_vals.get(field), new_val, "success")
            except Exception as e:
                any_failure = True
                results["campaign"] = {"status": "error", "campaign_id": camp_id, "error": str(e)}
                for field, new_val in updates.items():
                    await _log_edit("campaign", camp_id, field, None, new_val, "failed", str(e))

    # ------------------------------------------------------------------
    # 3. Ad Set-level changes
    # ------------------------------------------------------------------
    for adset_change in payload.get("adset_changes", []):
        adset_id = adset_change.get("adset_id", "")
        raw_updates = adset_change.get("updates", {})
        validation = EditValidator.validate_adset(raw_updates)
        all_warnings.extend(validation["warnings"])

        if validation["errors"]:
            results["ad_sets"].append({"adset_id": adset_id, "status": "validation_error", "errors": validation["errors"]})
            continue

        if not validation["valid_updates"] or not adset_id:
            continue

        updates = dict(validation["valid_updates"])

        # Transform budget fields
        for bfield in ("daily_budget", "lifetime_budget", "bid_amount"):
            if bfield in updates:
                updates[bfield] = int(float(updates[bfield]) * multiplier)

        # Fetch current adset values BEFORE building targeting so we can merge
        # the existing targeting (with its geo_locations) onto the partial update.
        # This prevents Meta error 100/1885364 "A location is missing" when the
        # edit payload only changes interests or age without resending locations.
        try:
            old_vals = await meta.get_adset_details(adset_id, access_token)
        except Exception as e:
            log.warning(f"[EDIT] Could not fetch current adset {adset_id} for merge: {e}")
            old_vals = {}

        # Transform targeting — merge existing targeting with new targeting first
        if "targeting" in updates:
            objective = payload.get("objective", "OUTCOME_TRAFFIC")
            existing_targeting = old_vals.get("targeting", {})
            # Merge: existing targeting is base, incoming changes override
            merged_targeting = {**existing_targeting, **updates["targeting"]}
            log.info(
                f"[EDIT] Merging targeting for adset {adset_id}: "
                f"existing_keys={list(existing_targeting.keys())} "
                f"incoming_keys={list(updates['targeting'].keys())}"
            )
            built_targeting = await _build_meta_targeting(
                merged_targeting,
                objective,
                meta=meta,
                ad_account_id=fb_account_id,
                access_token=access_token,
            )

            # Safety net: _build_meta_targeting may strip geo_locations if all city
            # resolutions fail and no countries are in the incoming payload.
            # In that case, restore geo_locations from the existing Meta targeting to
            # prevent error 100/1885364 "A location is missing".
            if not built_targeting.get("geo_locations") and existing_targeting.get("geo_locations"):
                log.warning(
                    f"[EDIT] geo_locations was lost during targeting build for adset {adset_id} "
                    f"(likely unresolvable city names) — restoring from existing Meta targeting."
                )
                built_targeting["geo_locations"] = existing_targeting["geo_locations"]

            log.info(
                f"[EDIT] Final targeting for adset {adset_id}: keys={list(built_targeting.keys())} "
                f"geo_locations={built_targeting.get('geo_locations')}"
            )
            updates["targeting"] = built_targeting


        try:
            await meta.update_ad_set(adset_id, access_token, updates)
            any_success = True
            results["ad_sets"].append({"adset_id": adset_id, "status": "success", "updated_fields": list(updates.keys())})
            for field, new_val in updates.items():
                await _log_edit("adset", adset_id, field, old_vals.get(field), new_val, "success")
        except Exception as e:
            any_failure = True
            results["ad_sets"].append({"adset_id": adset_id, "status": "error", "error": str(e)})
            for field, new_val in updates.items():
                await _log_edit("adset", adset_id, field, None, new_val, "failed", str(e))

    # ------------------------------------------------------------------
    # 4. Ad-level changes
    # ------------------------------------------------------------------
    for ad_change in payload.get("ad_changes", []):
        ad_id = ad_change.get("ad_id", "")
        raw_updates = ad_change.get("updates", {})
        validation = EditValidator.validate_ad(raw_updates)
        all_warnings.extend(validation["warnings"])

        if validation["errors"]:
            results["ads"].append({"ad_id": ad_id, "status": "validation_error", "errors": validation["errors"]})
            continue

        if not validation["valid_updates"] or not ad_id:
            continue

        updates = dict(validation["valid_updates"])
        try:
            old_vals = await meta.get_ad_details(ad_id, access_token)
            await meta.update_ad(ad_id, access_token, updates)
            any_success = True
            results["ads"].append({"ad_id": ad_id, "status": "success", "updated_fields": list(updates.keys())})
            for field, new_val in updates.items():
                await _log_edit("ad", ad_id, field, old_vals.get(field), new_val, "success")
        except Exception as e:
            any_failure = True
            results["ads"].append({"ad_id": ad_id, "status": "error", "error": str(e)})
            for field, new_val in updates.items():
                await _log_edit("ad", ad_id, field, None, new_val, "failed", str(e))

    # ------------------------------------------------------------------
    # 5. Creative swaps
    # ------------------------------------------------------------------
    for swap in payload.get("creative_swaps", []):
        ad_id = swap.get("ad_id", "")
        ad_copy = swap.get("ad_copy", {})
        creative_params = swap.get("creative", {})
        page_id = swap.get("page_id", "")
        objective = swap.get("objective", "OUTCOME_TRAFFIC")

        if not ad_id:
            continue

        # Policy check on new ad copy
        if ad_copy:
            policy_payload = {
                "campaign_name": "edited campaign",
                "objective": objective,
                "daily_budget": 1000,
                "targeting": {"age_min": 18, "age_max": 65},
                "ad_copy": ad_copy,
                "creative": creative_params,
            }
            policy_result = evaluate_ad_policy(policy_payload)
            if policy_result["status"] == "REJECTED":
                first_error = next(
                    (v["message"] for v in policy_result["violations"] if v["severity"] == "ERROR"),
                    "Policy violation.",
                )
                results["creative_swaps"].append({
                    "ad_id": ad_id, "status": "rejected",
                    "reason": first_error, "violations": policy_result["violations"],
                })
                await _log_edit("creative_swap", ad_id, "ad_copy", None, ad_copy, "failed", first_error)
                any_failure = True
                continue

        # Resolve page_id if not provided
        if not page_id:
            try:
                pages = await meta.get_facebook_pages(access_token)
                if pages:
                    page_id = pages[0].get("id", "")
            except Exception:
                pass

        swap_result = await swap_service.swap_creative(
            ad_account_id=fb_account_id,
            access_token=access_token,
            ad_fb_id=ad_id,
            ad_copy=ad_copy,
            creative_params=creative_params,
            page_id=page_id,
            objective=objective,
        )

        results["creative_swaps"].append(swap_result)
        if swap_result["status"] == "success":
            any_success = True
            await _log_edit(
                "creative_swap", ad_id, "creative",
                {"creative_id": swap_result.get("old_creative_id")},
                {"creative_id": swap_result.get("new_creative_id")},
                "success",
            )
        else:
            any_failure = True
            await _log_edit(
                "creative_swap", ad_id, "creative",
                None, ad_copy, "failed", swap_result.get("error"),
            )

    # ------------------------------------------------------------------
    # 6. Commit and return
    # ------------------------------------------------------------------
    await db.commit()

    if any_success and not any_failure:
        overall_status = "success"
    elif any_success and any_failure:
        overall_status = "partial_success"
    else:
        overall_status = "error"

    log.info(f"[EDIT V2] Complete. status={overall_status} log_entries={len(edit_log_ids)}")
    return {
        "status": overall_status,
        "results": results,
        "warnings": all_warnings,
        "edit_log_ids": edit_log_ids,
    }


# ---------------------------------------------------------------------------
# 5. Get Edit History
# ---------------------------------------------------------------------------

async def get_edit_history(
    db: AsyncSession,
    user_id: int,
    campaign_fb_id: str = "",
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Fetch edit history for a campaign or all campaigns for a user."""
    query = select(CampaignEditLog).where(CampaignEditLog.user_id == user_id)
    if campaign_fb_id:
        query = query.where(CampaignEditLog.campaign_fb_id == campaign_fb_id)
    query = query.order_by(CampaignEditLog.created_at.desc()).limit(limit)

    result = await db.execute(query)
    logs = result.scalars().all()

    return [
        {
            "id": entry.id,
            "entity_type": entry.entity_type,
            "entity_fb_id": entry.entity_fb_id,
            "field_name": entry.field_name,
            "old_value": entry.old_value,
            "new_value": entry.new_value,
            "status": entry.status,
            "error_message": entry.error_message,
            "created_at": entry.created_at.isoformat() if entry.created_at else None,
        }
        for entry in logs
    ]
