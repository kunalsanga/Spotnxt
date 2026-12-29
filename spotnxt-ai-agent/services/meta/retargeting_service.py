# services/meta/retargeting_service.py
"""
Retargeting Service

Orchestrates the full retargeting flow:
  Step 1 — Fetch leads from a past campaign's Lead Gen Forms
  Step 2 — Normalize the leads into upload-ready records
  Step 3 — Create a Custom Audience on Meta with those leads
  Step 4 — Return the audience ID ready to use in a new campaign

Supports two lead sources:
  A. AUTO: Automatically fetch leads from a campaign's lead gen forms via Meta API
  B. MANUAL: Accept a pre-built list of records (email/phone) from the frontend

Usage:
    svc = RetargetingService(meta_service)

    # Auto-fetch from a past campaign:
    result = await svc.build_retargeting_audience_from_campaign(
        db=db, user_id=1, ad_account_db_id=5,
        ad_account_id="act_123", access_token="...",
        campaign_fb_id="23851...", page_id="101...",
        audience_name="Retarget - Campaign 1 Leads",
    )

    # Manual list:
    result = await svc.build_retargeting_audience_from_records(
        db=db, user_id=1, ad_account_db_id=5,
        ad_account_id="act_123", access_token="...",
        records=[{"EMAIL": "a@b.com"}],
        audience_name="Retarget - My Customer List",
    )
"""

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from services.meta.meta_api import MetaAdsService
from services.meta.customer_list_audience import CustomerListAudienceService

log = logging.getLogger("retargeting_service")


# ---------------------------------------------------------------------------
# Lead field name mapping
# Meta Lead Gen forms use lowercase names like "email", "phone_number",
# "full_name", "first_name", "last_name", etc.
# Our CustomerListAudienceService expects uppercase Meta-format keys:
#   EMAIL, PHONE, FN, LN, etc.
# ---------------------------------------------------------------------------
_FIELD_MAP = {
    "email":        "EMAIL",
    "phone_number": "PHONE",
    "phone":        "PHONE",
    "first_name":   "FN",
    "last_name":    "LN",
    "full_name":    "FN",   # We split full_name into FN only (LN optional)
    "city":         "CT",
    "state":        "ST",
    "zip_code":     "ZP",
    "zipcode":      "ZP",
    "zip":          "ZP",
    "country":      "COUNTRY",
    "gender":       "GEN",
    "date_of_birth": "DOB",
    "dob":          "DOB",
}


def _normalize_lead_to_record(lead: Dict[str, Any]) -> Dict[str, str]:
    """
    Convert a single Meta Lead Gen lead (with field_data array) into
    a flat dict with uppercase keys suitable for audience upload.

    Input format (from Meta):
        {"field_data": [
            {"name": "email", "values": ["alice@example.com"]},
            {"name": "phone_number", "values": ["+919876543210"]},
        ]}

    Output format:
        {"EMAIL": "alice@example.com", "PHONE": "+919876543210"}
    """
    record: Dict[str, str] = {}
    for field in lead.get("field_data", []):
        raw_name = field.get("name", "").lower().strip()
        values = field.get("values", [])
        if not values or not values[0]:
            continue

        value = str(values[0]).strip()
        if not value:
            continue

        mapped_key = _FIELD_MAP.get(raw_name)
        if mapped_key:
            # Handle full_name: split into first and last name
            if raw_name == "full_name" and " " in value:
                parts = value.split(" ", 1)
                record["FN"] = parts[0]
                record["LN"] = parts[1]
            else:
                record[mapped_key] = value

    return record


class RetargetingService:
    """
    High-level service that bridges lead retrieval with audience creation
    to enable one-click retargeting from past campaigns.
    """

    def __init__(self, meta: MetaAdsService):
        self.meta = meta
        self.audience_svc = CustomerListAudienceService(meta)

    # -----------------------------------------------------------------------
    # Public: Fetch leads from a campaign and create a retargeting audience
    # -----------------------------------------------------------------------

    async def build_retargeting_audience_from_campaign(
        self,
        db:               AsyncSession,
        user_id:          int,
        ad_account_db_id: int,
        ad_account_id:    str,
        access_token:     str,
        campaign_fb_id:   str,
        page_id:          str,
        audience_name:    str = "",
        description:      str = "",
    ) -> Dict[str, Any]:
        """
        Full auto-retargeting flow:
          1. Get the Page Access Token (required for lead retrieval)
          2. Fetch all Lead Gen Forms for the page
          3. Download leads from each form
          4. Normalize leads into upload-ready records
          5. Create a Custom Audience and upload the records
          6. Return the audience ID

        Returns:
            {
              "status": "success" | "error",
              "audience_id": "<meta_audience_id>",
              "leads_found": N,
              "records_uploaded": M,
              "forms_scanned": K,
              "db_id": <local_db_id>,
            }
        """
        # Step 1: Get Page Access Token
        # Lead retrieval requires a Page token, not a User token
        log.info(f"[RETARGET] Starting retargeting flow for campaign {campaign_fb_id}")

        page_access_token = access_token  # fallback
        try:
            pages = await self.meta.get_facebook_pages(access_token)
            page_match = next(
                (p for p in pages if p.get("id") == page_id),
                None,
            )
            if page_match and page_match.get("access_token"):
                page_access_token = page_match["access_token"]
                log.info(f"[RETARGET] Using Page Access Token for page {page_id}")
            else:
                log.warning(
                    f"[RETARGET] Could not find Page Token for page {page_id}. "
                    "Falling back to User Token (may fail for lead retrieval)."
                )
        except Exception as e:
            log.warning(f"[RETARGET] Failed to fetch pages: {e}. Using User Token.")

        # Step 2: Fetch Lead Gen Forms for this page
        try:
            forms = await self.meta.get_lead_forms_for_page(page_id, page_access_token)
        except Exception as e:
            log.error(f"[RETARGET] Failed to fetch lead forms: {e}")
            return {
                "status": "error",
                "stage": "fetch_lead_forms",
                "message": str(e),
            }

        if not forms:
            return {
                "status": "error",
                "stage": "fetch_lead_forms",
                "message": (
                    f"No Lead Gen Forms found for page {page_id}. "
                    "Make sure the past campaign used Lead Generation objective."
                ),
            }

        # Step 3: Download leads from all forms
        all_leads: List[Dict[str, Any]] = []
        forms_scanned = 0
        for form in forms:
            form_id = form.get("id", "")
            if not form_id:
                continue
            forms_scanned += 1
            try:
                leads = await self.meta.get_leads_from_form(form_id, page_access_token)
                all_leads.extend(leads)
                log.info(f"[RETARGET] Form {form_id} ({form.get('name', '?')}): {len(leads)} lead(s)")
            except Exception as e:
                log.warning(f"[RETARGET] Failed to fetch leads from form {form_id}: {e}")

        if not all_leads:
            return {
                "status": "error",
                "stage": "fetch_leads",
                "message": (
                    f"No leads found across {forms_scanned} form(s). "
                    "The forms may be empty or the campaign hasn't generated leads yet."
                ),
                "forms_scanned": forms_scanned,
            }

        # Step 4: Normalize leads into upload-ready records
        records = []
        for lead in all_leads:
            record = _normalize_lead_to_record(lead)
            # Only include records that have at least email or phone
            if record.get("EMAIL") or record.get("PHONE"):
                records.append(record)

        if not records:
            return {
                "status": "error",
                "stage": "normalize_leads",
                "message": (
                    f"Found {len(all_leads)} lead(s) but none contained email or phone. "
                    "Cannot create a retargeting audience without contact information."
                ),
                "leads_found": len(all_leads),
            }

        log.info(f"[RETARGET] Normalized {len(records)} valid record(s) from {len(all_leads)} lead(s)")

        # Step 5: Create the Custom Audience and upload
        if not audience_name:
            audience_name = f"SpotNxt - Retarget - Campaign {campaign_fb_id[-6:]}"

        if not description:
            description = (
                f"Auto-generated retargeting audience from {len(records)} leads "
                f"collected across {forms_scanned} lead gen form(s)."
            )

        try:
            result = await self.audience_svc.create_and_upload(
                db=db,
                user_id=user_id,
                ad_account_db_id=ad_account_db_id,
                ad_account_id=ad_account_id,
                access_token=access_token,
                name=audience_name,
                records=records,
                description=description,
            )
        except Exception as e:
            log.error(f"[RETARGET] Audience creation failed: {e}")
            return {
                "status": "error",
                "stage": "create_audience",
                "message": str(e),
                "leads_found": len(all_leads),
                "records_ready": len(records),
            }

        # Step 6: Return result
        result["leads_found"] = len(all_leads)
        result["records_uploaded"] = len(records)
        result["forms_scanned"] = forms_scanned
        log.info(
            f"[RETARGET] ✅ Retargeting audience created: {result.get('audience_id')} "
            f"({len(records)} records from {forms_scanned} form(s))"
        )
        return result

    # -----------------------------------------------------------------------
    # Public: Create retargeting audience from a manually provided list
    # -----------------------------------------------------------------------

    async def build_retargeting_audience_from_records(
        self,
        db:               AsyncSession,
        user_id:          int,
        ad_account_db_id: int,
        ad_account_id:    str,
        access_token:     str,
        records:          List[Dict[str, str]],
        audience_name:    str = "SpotNxt - Retargeting Audience",
        description:      str = "",
    ) -> Dict[str, Any]:
        """
        Create a retargeting audience from a pre-built list of records.
        This is for cases where the frontend already has the lead data
        (e.g., from a CRM export or manual CSV upload).

        Args:
            records: List of dicts like [{"EMAIL": "a@b.com", "PHONE": "+91..."}]

        Returns same shape as build_retargeting_audience_from_campaign.
        """
        if not records:
            return {"status": "error", "message": "No records provided."}

        if not description:
            description = f"Manually uploaded retargeting audience with {len(records)} contact(s)."

        result = await self.audience_svc.create_and_upload(
            db=db,
            user_id=user_id,
            ad_account_db_id=ad_account_db_id,
            ad_account_id=ad_account_id,
            access_token=access_token,
            name=audience_name,
            records=records,
            description=description,
        )
        result["records_uploaded"] = len(records)
        return result

    # -----------------------------------------------------------------------
    # Public: Fetch lead summary for a campaign (preview before retargeting)
    # -----------------------------------------------------------------------

    async def preview_campaign_leads(
        self,
        access_token:   str,
        page_id:        str,
    ) -> Dict[str, Any]:
        """
        Preview how many leads are available from a page's lead forms.
        This allows the frontend to show a summary before the user
        commits to creating a retargeting audience.

        Returns:
            {
              "forms": [
                {"id": "...", "name": "...", "leads_count": N, "status": "..."},
              ],
              "total_leads": N,
            }
        """
        # Get Page Access Token
        page_access_token = access_token
        try:
            pages = await self.meta.get_facebook_pages(access_token)
            page_match = next((p for p in pages if p.get("id") == page_id), None)
            if page_match and page_match.get("access_token"):
                page_access_token = page_match["access_token"]
        except Exception:
            pass

        try:
            forms = await self.meta.get_lead_forms_for_page(page_id, page_access_token)
        except Exception as e:
            return {
                "status": "error",
                "message": f"Could not fetch lead forms: {e}",
                "forms": [],
                "total_leads": 0,
            }

        total_leads = sum(int(f.get("leads_count", 0)) for f in forms)
        return {
            "status": "success",
            "forms": [
                {
                    "id":          f.get("id"),
                    "name":        f.get("name"),
                    "leads_count": int(f.get("leads_count", 0)),
                    "status":      f.get("status"),
                    "created_time": f.get("created_time"),
                }
                for f in forms
            ],
            "total_leads": total_leads,
        }

    # -----------------------------------------------------------------------
    # Public: Create an Engagement Custom Audience from a campaign
    # -----------------------------------------------------------------------

    async def build_engagement_audience_from_campaign(
        self,
        db:               AsyncSession,
        user_id:          int,
        ad_account_db_id: int,
        ad_account_id:    str,
        access_token:     str,
        campaign_fb_id:   str,
        page_id:          str,
        audience_name:    str = "",
        description:      str = "",
        retention_days:   int = 365,
    ) -> Dict[str, Any]:
        """
        Create an Engagement Custom Audience (Video Views or Page Engagement)
        based on the ads running in a past campaign.
        """
        import json
        from models.meta.audience import MetaAudience, AudienceType, AudienceSubtype, AudienceStatus

        log.info(f"[RETARGET] Starting engagement retargeting for campaign {campaign_fb_id}")
        
        # 1. Fetch ads and extract video IDs
        try:
            ads = await self.meta.get_ads_for_campaign(campaign_fb_id, access_token)
        except Exception as e:
            log.error(f"[RETARGET] Failed to fetch ads: {e}")
            return {"status": "error", "stage": "fetch_ads", "message": str(e)}

        video_ids = []
        for ad in ads:
            creative = ad.get("creative", {})
            vid = creative.get("video_id")
            if vid and vid not in video_ids:
                video_ids.append(vid)

        # 2. Define the Audience parameters
        retention_seconds = retention_days * 24 * 60 * 60

        if video_ids:
            subtype = "VIDEO"
            if not audience_name:
                audience_name = f"SpotNxt - Video Views - Campaign {campaign_fb_id[-6:]}"
            if not description:
                description = f"Auto-generated Video Views audience for {len(video_ids)} video(s) from campaign {campaign_fb_id}."
            
        # Meta's API currently has an unresolvable bug where it rejects all documented formats
        # for VIDEO subtype custom audiences (throwing either 'syntax too old' or 'format not available').
        # We will safely fall back to a Page Engagement audience for the entire campaign, which captures
        # all interactions (including video views on the page).

        subtype = "ENGAGEMENT"
        if not audience_name:
            audience_name = f"SpotNxt - Page Engagement - Campaign {campaign_fb_id[-6:]}"
        if not description:
            description = f"Auto-generated Page Engagement audience for campaign {campaign_fb_id}."
        
        # We must use "page_engaged" or similar valid events for Facebook Page interactions.
        # DO NOT specify 'subtype': 'ENGAGEMENT' because Meta's Graph API automatically infers the 
        # subtype from the rule. Explicitly setting it causes a legacy validation bug resulting in
        # '(#2654) Invalid event name for custom audience'.
        rule = {
            "inclusions": {
                "operator": "or",
                "rules": [
                    {
                        "event_sources": [{"id": page_id, "type": "page"}],
                        "retention_seconds": retention_seconds,
                        "filter": {
                            "operator": "and",
                            "filters": [
                                {
                                    "field": "event",
                                    "operator": "eq",
                                    "value": "page_engaged"
                                }
                            ]
                        }
                    }
                ]
            }
        }

        params = {
            "name": audience_name,
            "description": description,
            "prefill": 1,
            "rule": json.dumps(rule)
        }

        # 3. Create Custom Audience
        try:
            resp = await self.meta.create_custom_audience(ad_account_id, access_token, params)
            meta_audience_id = resp["id"]
        except Exception as e:
            log.error(f"[RETARGET] Failed to create {subtype} audience: {e}")
            return {"status": "error", "stage": "create_audience", "message": str(e)}

        # 4. Save to DB
        db_audience = MetaAudience(
            user_id=user_id,
            ad_account_id=ad_account_db_id,
            meta_audience_id=meta_audience_id,
            audience_type=AudienceType.WARM,
            subtype=AudienceSubtype(subtype),
            name=audience_name,
            description=description,
            status=AudienceStatus.READY,
            record_count=0,
        )
        db.add(db_audience)
        await db.commit()

        log.info(f"[RETARGET] ✅ Engagement audience created: {meta_audience_id} ({subtype})")
        return {
            "status": "success",
            "audience_id": meta_audience_id,
            "audience_type": subtype,
            "db_id": db_audience.id,
            "videos_found": len(video_ids)
        }
