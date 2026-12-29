# api/routes/meta/audiences.py
"""
Audience Management API Routes

POST /api/audiences          — Create audience (pixel-based OR customer-list)
GET  /api/audiences          — List all audiences for an ad account
GET  /api/audiences/{id}     — Get a single audience by local DB id
POST /api/audiences/{id}/upload-users — Upload / replace users on an existing audience
"""

import logging
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.session import get_async_db
from models.meta.ad_accounts import MetaAdAccount
from models.meta.audience import MetaAudience, AudienceType, AudienceStatus
from services.meta.meta_api import MetaAdsService
from services.meta.audience_builder import AudienceBuilder
from services.meta.customer_list_audience import CustomerListAudienceService
from services.auth import get_current_user

log = logging.getLogger("api.audiences")
router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------

class CreateAudienceRequest(BaseModel):
    user_id:       int
    ad_account_id: str = Field(..., description="Meta ad account id, e.g. act_123")
    name:          str = Field(..., min_length=1, max_length=255)
    description:   str = ""
    audience_type: str = Field("CUSTOM_LIST", description="WARM | HOT | CUSTOM_LIST")
    pixel_id: Optional[str] = None
    page_id:  Optional[str] = None
    records: List[Dict[str, str]] = Field(default_factory=list)
    # Renamed from 'schema' → 'upload_schema' to avoid Pydantic BaseModel attribute clash
    upload_schema: Optional[List[str]] = Field(None, alias="schema")
    customer_file_source: str = "USER_PROVIDED_ONLY"

    model_config = {"populate_by_name": True}


class UploadUsersRequest(BaseModel):
    user_id:       int
    ad_account_id: str
    records:       List[Dict[str, str]] = Field(..., min_length=1)
    upload_schema: Optional[List[str]] = Field(None, alias="schema")
    replace:       bool = Field(False, description="True = replace all existing users; False = append")

    model_config = {"populate_by_name": True}



# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _get_ad_account(db: AsyncSession, user_id: int, fb_account_id: str) -> MetaAdAccount:
    result = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == fb_account_id,
            MetaAdAccount.user_id == user_id,
        )
    )
    acc = result.scalar_one_or_none()
    if not acc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Ad account '{fb_account_id}' not found or access denied for user {user_id}.",
        )
    return acc


# ---------------------------------------------------------------------------
# POST /api/audiences — Create audience
# ---------------------------------------------------------------------------

@router.post("/audiences", tags=["Audiences"])
async def create_audience(
    request: CreateAudienceRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    Create a Meta Custom Audience.

    - **CUSTOM_LIST**: Upload a list of customer emails/phones. Records are
      auto-hashed with SHA256 before being sent to Meta.
    - **WARM**: Website visitors (pixel-based, 30-day window).
    - **HOT**: Add-to-cart / Checkout initiators (pixel-based).

    Returns the new audience_id and upload status.
    """
    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    access_token = ad_account.access_token

    # Use stored pixel_id if not passed in the request
    resolved_pixel_id = request.pixel_id or ad_account.pixel_id or ""
    resolved_page_id  = request.page_id or ""

    audience_type = request.audience_type.upper()
    meta = MetaAdsService()

    # --- CUSTOM_LIST flow ---
    if audience_type == "CUSTOM_LIST":
        if not request.records:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="'records' is required for CUSTOM_LIST audience type.",
            )
        svc = CustomerListAudienceService(meta)
        result = await svc.create_and_upload(
            db=db,
            user_id=request.user_id,
            ad_account_db_id=ad_account.id,
            ad_account_id=request.ad_account_id,
            access_token=access_token,
            name=request.name,
            records=request.records,
            description=request.description,
            customer_file_source=request.customer_file_source,
            schema=request.schema,
        )
        if result.get("status") == "error":
            return JSONResponse(status_code=status.HTTP_502_BAD_GATEWAY, content=result)
        return JSONResponse(status_code=status.HTTP_201_CREATED, content=result)

    # --- WARM / HOT pixel-based flow ---
    elif audience_type in ("WARM", "HOT"):
        if not resolved_pixel_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="'pixel_id' is required for WARM/HOT audiences. "
                       "Pass it in the request or store it on the ad account.",
            )
        builder = AudienceBuilder(meta)
        funnel  = await builder.build_funnel_audiences(
            ad_account_id=request.ad_account_id,
            access_token=access_token,
            pixel_id=resolved_pixel_id,
            page_id=resolved_page_id,
        )
        return JSONResponse(status_code=status.HTTP_201_CREATED, content={
            "status":        "success",
            "audience_type": audience_type,
            "funnel":        funnel,
        })

    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown audience_type '{audience_type}'. Use CUSTOM_LIST, WARM, or HOT.",
        )


# ---------------------------------------------------------------------------
# GET /api/audiences — List all audiences
# ---------------------------------------------------------------------------

@router.get("/audiences", tags=["Audiences"])
async def list_audiences(
    ad_account_id: str,
    user_id:       int,
    db:            AsyncSession = Depends(get_async_db),
):
    """
    List all audiences stored in SpotNXT DB for this ad account.
    Also fetches live data from Meta to show approximate_count and operation_status.
    """
    ad_account = await _get_ad_account(db, user_id, ad_account_id)

    # Fetch from our DB
    result = await db.execute(
        select(MetaAudience).where(
            MetaAudience.ad_account_id == ad_account.id,
            MetaAudience.user_id == user_id,
        )
    )
    db_audiences = result.scalars().all()

    # Fetch live metadata from Meta
    meta = MetaAdsService()
    try:
        live_audiences = await meta.list_custom_audiences(ad_account_id, ad_account.access_token)
        live_map = {a["id"]: a for a in live_audiences}
    except Exception as e:
        log.warning(f"[AUDIENCES] Could not fetch live Meta data: {e}")
        live_map = {}

    # Merge DB + live data
    audience_list = []
    for aud in db_audiences:
        live = live_map.get(aud.meta_audience_id, {})
        audience_list.append({
            "id":               aud.id,
            "meta_audience_id": aud.meta_audience_id,
            "name":             aud.name,
            "audience_type":    aud.audience_type,
            "subtype":          aud.subtype,
            "status":           aud.status,
            "record_count":     aud.record_count,
            "created_at":       aud.created_at.isoformat() if aud.created_at else None,
            # Live Meta data
            "approximate_count":  live.get("approximate_count"),
            "operation_status":   live.get("operation_status"),
        })

    return {"audiences": audience_list, "total": len(audience_list)}


# ---------------------------------------------------------------------------
# GET /api/audiences/{id} — Get single audience
# ---------------------------------------------------------------------------

@router.get("/audiences/{audience_id}", tags=["Audiences"])
async def get_audience(
    audience_id: int,
    user_id:     int,
    db:          AsyncSession = Depends(get_async_db),
):
    """
    Get details of a single audience by its local DB id.
    Includes live Meta metadata (approximate_count, operation_status).
    """
    result = await db.execute(
        select(MetaAudience).where(
            MetaAudience.id == audience_id,
            MetaAudience.user_id == user_id,
        )
    )
    aud = result.scalar_one_or_none()
    if not aud:
        raise HTTPException(status_code=404, detail=f"Audience id={audience_id} not found.")

    # Fetch live data from Meta
    meta  = MetaAdsService()
    ad_account = await db.execute(
        select(MetaAdAccount).where(MetaAdAccount.id == aud.ad_account_id)
    )
    acc = ad_account.scalar_one_or_none()
    live: Dict[str, Any] = {}
    if acc and aud.meta_audience_id:
        try:
            live_list = await meta.list_custom_audiences(acc.fb_account_id, acc.access_token)
            live = next((a for a in live_list if a["id"] == aud.meta_audience_id), {})
        except Exception as e:
            log.warning(f"[AUDIENCES] Could not fetch live detail: {e}")

    return {
        "id":               aud.id,
        "meta_audience_id": aud.meta_audience_id,
        "name":             aud.name,
        "description":      aud.description,
        "audience_type":    aud.audience_type,
        "subtype":          aud.subtype,
        "status":           aud.status,
        "record_count":     aud.record_count,
        "upload_schema":    aud.upload_schema,
        "last_upload_session": aud.last_upload_session,
        "created_at":       aud.created_at.isoformat() if aud.created_at else None,
        # Live from Meta
        "approximate_count":  live.get("approximate_count"),
        "operation_status":   live.get("operation_status"),
    }


# ---------------------------------------------------------------------------
# POST /api/audiences/{id}/upload-users — Upload or replace users
# ---------------------------------------------------------------------------

@router.post("/audiences/{audience_id}/upload-users", tags=["Audiences"])
async def upload_users(
    audience_id: int,
    request:     UploadUsersRequest,
    db:          AsyncSession = Depends(get_async_db),
):
    """
    Add more users to an existing custom-list audience, or replace all existing users.

    - **replace=false** (default): append records to the existing audience
    - **replace=true**:  wipe existing users and replace with new list (≤ 10,000 records)
    """
    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    meta = MetaAdsService()
    svc  = CustomerListAudienceService(meta)

    if request.replace:
        result = await svc.replace_list(
            db=db,
            db_audience_id=audience_id,
            access_token=ad_account.access_token,
            records=request.records,
            schema=request.schema,
        )
    else:
        # Append: fetch the existing audience's meta_audience_id and upload
        db_result = await db.execute(
            select(MetaAudience).where(
                MetaAudience.id == audience_id,
                MetaAudience.user_id == request.user_id,
            )
        )
        aud = db_result.scalar_one_or_none()
        if not aud:
            raise HTTPException(status_code=404, detail=f"Audience id={audience_id} not found.")

        from services.meta.customer_list_audience import _detect_schema, BATCH_SIZE
        upload_schema = request.schema or aud.upload_schema or _detect_schema(request.records)
        session_id    = int(time.time() * 1000)
        records       = request.records
        batches       = [records[i: i + BATCH_SIZE] for i in range(0, len(records), BATCH_SIZE)]
        total_batches = len(batches)
        failed = []
        for seq, batch in enumerate(batches, start=1):
            try:
                await meta.upload_users_to_audience(
                    audience_id=aud.meta_audience_id,
                    access_token=ad_account.access_token,
                    schema=upload_schema,
                    records=batch,
                    session_id=session_id,
                    batch_seq=seq,
                    last_batch=(seq == total_batches),
                )
            except Exception as e:
                failed.append({"batch": seq, "error": str(e)})

        # Update record count
        aud.record_count = (aud.record_count or 0) + len(records)
        aud.status = AudienceStatus.READY if not failed else AudienceStatus.FAILED
        await db.commit()
        result = {
            "status": "success" if not failed else "partial",
            "audience_id": aud.meta_audience_id,
            "records_added": len(records),
            "failed_batches": failed,
        }

    if result.get("status") == "error":
        return JSONResponse(status_code=status.HTTP_502_BAD_GATEWAY, content=result)
    return JSONResponse(status_code=status.HTTP_200_OK, content=result)

# ---------------------------------------------------------------------------
# GET /api/audiences/targeting/search — Search detailed targeting
# ---------------------------------------------------------------------------

@router.get("/audiences/targeting/search", tags=["Audiences"])
async def search_targeting_interests(
    q: str,
    ad_account_id: str,
    db: AsyncSession = Depends(get_async_db),
    user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Search for detailed targeting interests in Meta.
    Used for populating dropdowns in the frontend.
    """
    if not q or len(q.strip()) < 2:
        return JSONResponse(status_code=200, content={"data": []})

    ad_account = await _get_ad_account(db, user.id, ad_account_id)
    
    meta = MetaAdsService()
    results = await meta.search_all_interests(
        ad_account_id=ad_account.fb_account_id,
        access_token=ad_account.access_token,
        query=q.strip(),
    )
    
    return JSONResponse(status_code=200, content={"data": results})
