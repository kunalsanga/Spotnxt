# services/meta/customer_list_audience.py
"""
Customer List Audience Service

Orchestrates the full customer-list upload flow to Meta:
  Step 1 — Create an empty CUSTOM audience container on Meta
  Step 2 — Split records into batches of ≤ 10,000
  Step 3 — Upload each batch (hashed PII) via /users endpoint
  Step 4 — Persist the audience record to our DB

Supports Multi-Key Matching (MKM) schema:
  EMAIL, PHONE, FN, LN, GEN, DOB, COUNTRY, EXTID, MADID, etc.

Usage:
    svc = CustomerListAudienceService(meta_service)
    result = await svc.create_and_upload(
        db=db,
        user_id=1,
        ad_account_db_id=5,
        ad_account_id="act_123",
        access_token="...",
        name="My Customer List",
        records=[{"EMAIL": "alice@example.com", "PHONE": "+919876543210"}],
    )
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from services.meta.meta_api import MetaAdsService
from models.meta.audience import (
    MetaAudience,
    AudienceType,
    AudienceSubtype,
    AudienceStatus,
)
from models.meta.async_job import AsyncJob, JobType, JobStatus

log = logging.getLogger("customer_list_audience")

BATCH_SIZE = 10_000   # Meta's hard limit per /users API call


def _detect_schema(records: List[Dict[str, str]]) -> List[str]:
    """
    Auto-detect which schema keys are present across all records.
    Returns only the keys that appear in at least one record.
    Priority order follows Meta's match rate recommendations.
    """
    priority = ["EMAIL", "PHONE", "FN", "LN", "GEN", "DOB", "DOBY", "DOBM", "DOBD",
                "CT", "ST", "ZP", "COUNTRY", "MADID", "EXTID"]
    all_keys = set()
    for rec in records:
        all_keys.update(rec.keys())
    # Return in priority order, only those present
    return [k for k in priority if k in all_keys]


class CustomerListAudienceService:

    def __init__(self, meta: MetaAdsService):
        self.meta = meta

    async def create_and_upload(
        self,
        db:                AsyncSession,
        user_id:           int,
        ad_account_db_id:  int,
        ad_account_id:     str,
        access_token:      str,
        name:              str,
        records:           List[Dict[str, str]],
        description:       str = "",
        customer_file_source: str = "USER_PROVIDED_ONLY",
        schema:            Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Full create + upload flow.

        1. Creates the Meta audience container (subtype=CUSTOM)
        2. Auto-detects schema if not provided
        3. Uploads records in batches of 10,000
        4. Saves to DB (meta_audiences table)

        Returns:
            {
              "status": "success" | "error",
              "audience_id": "<meta_audience_id>",
              "name": "...",
              "record_count": N,
              "batches": K,
              "db_id": <local_db_id>,
            }
        """
        if not records:
            return {"status": "error", "message": "No records provided"}

        # Auto-detect schema from the records if not explicitly given
        upload_schema = schema or _detect_schema(records)
        if not upload_schema:
            return {"status": "error", "message": "Could not determine schema — records have no recognised keys"}

        # --- Step 1: Create the empty audience on Meta ---
        try:
            create_resp = await self.meta.create_customer_list_audience(
                ad_account_id=ad_account_id,
                access_token=access_token,
                name=name,
                description=description,
                customer_file_source=customer_file_source,
            )
            meta_audience_id = create_resp["id"]
            log.info(f"[CUST_LIST] ✅ Audience container created: {meta_audience_id}")
        except Exception as e:
            log.error(f"[CUST_LIST] ❌ Failed to create audience container: {e}")
            return {"status": "error", "stage": "create_audience", "message": str(e)}

        # --- Step 2: Save an initial DB record (UPLOADING state) ---
        db_audience = MetaAudience(
            user_id=user_id,
            ad_account_id=ad_account_db_id,
            meta_audience_id=meta_audience_id,
            audience_type=AudienceType.CUSTOM_LIST,
            subtype=AudienceSubtype.CUSTOM,
            name=name,
            description=description,
            status=AudienceStatus.UPLOADING,
            upload_schema=upload_schema,
            record_count=len(records),
        )
        db.add(db_audience)
        await db.flush()   # get db_audience.id without committing
        log.info(f"[CUST_LIST] DB audience record created (id={db_audience.id})")

        # --- Step 3: Upload in batches ---
        session_id = int(time.time() * 1000)  # unique millisecond timestamp
        batches    = [records[i: i + BATCH_SIZE] for i in range(0, len(records), BATCH_SIZE)]
        total_batches   = len(batches)
        failed_batches  = []

        for seq, batch in enumerate(batches, start=1):
            is_last = (seq == total_batches)
            try:
                await self.meta.upload_users_to_audience(
                    audience_id=meta_audience_id,
                    access_token=access_token,
                    schema=upload_schema,
                    records=batch,
                    session_id=session_id,
                    batch_seq=seq,
                    last_batch=is_last,
                )
                log.info(f"[CUST_LIST] ✅ Batch {seq}/{total_batches} uploaded")
            except Exception as e:
                log.error(f"[CUST_LIST] ❌ Batch {seq} failed: {e}")
                failed_batches.append({"batch": seq, "error": str(e)})

        # --- Step 4: Update DB status ---
        final_status = AudienceStatus.READY if not failed_batches else AudienceStatus.FAILED
        db_audience.status = final_status
        db_audience.last_upload_session = {
            "session_id":     session_id,
            "total_batches":  total_batches,
            "failed_batches": failed_batches,
        }
        await db.commit()
        log.info(f"[CUST_LIST] Upload complete. status={final_status}")

        return {
            "status":       "success" if not failed_batches else "partial",
            "audience_id":  meta_audience_id,
            "name":         name,
            "record_count": len(records),
            "batches":      total_batches,
            "failed_batches": failed_batches,
            "db_id":        db_audience.id,
        }

    async def replace_list(
        self,
        db:               AsyncSession,
        db_audience_id:   int,
        access_token:     str,
        records:          List[Dict[str, str]],
        schema:           Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Replace all users in an existing customer-list audience.
        Fetches the meta_audience_id from our DB, then calls /usersreplace.
        Only supports ≤ 10,000 records (Meta limitation on replace endpoint).
        """
        from sqlalchemy import select
        result = await db.execute(
            select(MetaAudience).where(MetaAudience.id == db_audience_id)
        )
        db_audience = result.scalar_one_or_none()
        if not db_audience:
            return {"status": "error", "message": f"Audience id={db_audience_id} not found in DB"}

        upload_schema = schema or db_audience.upload_schema or _detect_schema(records)
        session_id    = int(time.time() * 1000)

        try:
            resp = await self.meta.replace_audience_users(
                audience_id=db_audience.meta_audience_id,
                access_token=access_token,
                schema=upload_schema,
                records=records,
                session_id=session_id,
            )
            db_audience.record_count = len(records)
            db_audience.status       = AudienceStatus.READY
            db_audience.updated_at   = datetime.now(timezone.utc)
            await db.commit()
            log.info(f"[CUST_LIST] ✅ Replaced audience {db_audience.meta_audience_id}")
            return {"status": "success", "audience_id": db_audience.meta_audience_id, "record_count": len(records)}
        except Exception as e:
            log.error(f"[CUST_LIST] ❌ Replace failed: {e}")
            return {"status": "error", "message": str(e)}
