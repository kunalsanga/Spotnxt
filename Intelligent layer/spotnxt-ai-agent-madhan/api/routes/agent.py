import logging
import json
import asyncio
from uuid import UUID
from datetime import datetime
from typing import List, Optional, Any

from fastapi import APIRouter, Depends, status, HTTPException, BackgroundTasks, Request, UploadFile, File, Form
from sse_starlette.sse import EventSourceResponse
from sqlalchemy.ext.asyncio import AsyncSession
from dependancies.trial_check import verify_trial_active

# DB & Models
from db.session import get_async_db, AsyncSessionLocal
from models.user import User
from services.auth import get_current_user
from schemas.agent import (
    AgentTriggerPayload,
    AgentTaskResponse,
    AgentTaskResultResponse,
    ClarificationPayload,
    RecommendationResponse 
)

# Services
from services import chat_history as chat_service
from services.agent import agent_task_service
from services.agent import agent_recommendation_service
from services.extraction.document_service import DocumentService
from services.agent.agent_task_utils import get_task_by_id_async
from services.agent.agent_runner_service import run_background_integrated_flow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agent", tags=["Agent"])

# =========================================================
# 📡 1. SSE STATUS STREAM (FIXED)
# =========================================================
@router.get("/stream/{task_id}")
async def stream_task_status(
    task_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    """
    High-Performance SSE Stream.
    """
    async def event_generator():
        logger.info(f"[SSE] Client connected for task {task_id}")
        event_count = 0
        try:
            while True:
                if await request.is_disconnected():
                    logger.info(f"[SSE] Client disconnected from task {task_id} (sent {event_count} events)")
                    break

                async with AsyncSessionLocal() as db:
                    task = await get_task_by_id_async(db, task_id, current_user.id)

                    if not task:
                        yield {
                            "event": "error",
                            "data": json.dumps({"error": "Task not found"})
                        }
                        break

                    # --- 🟢 FIX: Handle missing 'updated_at' column ---
                    # We try to get 'updated_at', if it fails/is None, we use 'created_at'
                    last_update = getattr(task, "updated_at", None) or task.created_at

                    payload = {
                        "id": str(task.id),
                        "status": task.status,
                        "updated_at": str(last_update)
                    }

                    if task.status == "COMPLETED":
                        payload["result"] = task.final_report
                        event_data = json.dumps(payload)
                        event_count += 1
                        logger.info(f"[SSE] Sending 'completed' event #{event_count} for task {task_id}")
                        yield { "event": "completed", "data": event_data }
                        break

                    elif task.status == "FAILED":
                        # Send error detail if available
                        error_msg = "Unknown Error"
                        if task.final_report and isinstance(task.final_report, dict):
                            error_msg = task.final_report.get("error", "Unknown Error")

                        payload["error"] = error_msg
                        event_data = json.dumps(payload)
                        event_count += 1
                        logger.info(f"[SSE] Sending 'failed' event #{event_count} for task {task_id}: {error_msg}")
                        yield { "event": "failed", "data": event_data }
                        break

                    else:
                        event_data = json.dumps(payload)
                        event_count += 1
                        logger.debug(f"[SSE] Sending 'update' event #{event_count} for task {task_id} (status: {task.status})")
                        yield { "event": "update", "data": event_data }

                await asyncio.sleep(2)
        except Exception as e:
            logger.error(f"[SSE] Error in event stream for task {task_id}: {e}")
            logger.error(traceback.format_exc())
            # Try to send error event to client if still connected
            try:
                if not await request.is_disconnected():
                    yield { "event": "error", "data": json.dumps({"error": f"Stream error: {str(e)}"}) }
            except:
                pass  # If we can't send error, just log it
        finally:
            logger.info(f"[SSE] Stream ended for task {task_id} (total events sent: {event_count})")

    return EventSourceResponse(event_generator())

# ... (The rest of your routes remain the same) ...
# Copy the '/task/async' and other routes from the previous version below
@router.post("/task/async", status_code=status.HTTP_202_ACCEPTED)
async def trigger_agent_async(
    payload: AgentTriggerPayload,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(verify_trial_active),
    ):
    try:
        # ---------- ENTRY trigger_agent_async ----------
        logger.info(f"[trigger_agent_async] ENTRY: Task creation request from user_id={current_user.id}, conversation_id={payload.conversation_id}")
        logger.info(f"[trigger_agent_async] Request received: {payload.model_dump()}")

        # 1. Handle Conversation ID
        logger.info(f"[trigger_agent_async] Creating/retrieving conversation")
        conversation = await chat_service.get_or_create_conversation_async(
            db, current_user, payload.conversation_id
        )
        logger.info(f"[trigger_agent_async] Conversation {conversation.id} ready")

        # 2. Fast Greetings (Optional Optimization)
        fast_messages = {"hi", "hello", "hey", "test"}
        if payload.requirement.strip().lower() in fast_messages:
            logger.info(f"[trigger_agent_async] Fast greeting detected, skipping full agent flow")
            reply = "Hello! 👋 I'm ready to optimize your ads. What's on your mind?"
            await chat_service.add_message_to_conversation_async(
                db, current_user, conversation.id, "user", payload.requirement
            )
            await chat_service.add_message_to_conversation_async(
                db, current_user, conversation.id, "assistant", reply
            )
            fake_task = await agent_task_service.create_task_async(
                db, current_user.id, conversation.id, status="COMPLETED"
            )
            logger.info(f"[trigger_agent_async] Fast greeting task completed: {fake_task.id}")
            return {
                "task_id": fake_task.id,
                "conversation_id": conversation.id,
                "status": "COMPLETED",
                "message": reply
            }

        # 3. Save User Message
        logger.info(f"[trigger_agent_async] Saving user message: {payload.requirement[:100]}...")
        await chat_service.add_message_to_conversation_async(
            db, current_user, conversation.id, role="user", content=payload.requirement
        )
        logger.info(f"[trigger_agent_async] User message saved to conversation {conversation.id}")

        # 4. Determine task type and Create Tracking Task
        task_type = payload.config.get("task_type", "ANALYSIS")
        logger.info(f"[trigger_agent_async] Determined task type: {task_type}")

        logger.info(f"[trigger_agent_async] Creating task in database")
        new_task = await agent_task_service.create_task_async(
            db,
            user_id=current_user.id,
            conversation_id=conversation.id,
            status="QUEUED",
            task_type=task_type,
            ad_account_id=payload.ad_account_id
        )
        logger.info(f"[trigger_agent_async] Task created successfully: {new_task.id}")

        # 5. Offload to Background
        logger.info(f"[trigger_agent_async] Offloading to background task via asyncio.create_task for task {new_task.id}")
        asyncio.create_task(
            run_background_integrated_flow(
                task_id=new_task.id,
                conversation_id=conversation.id,
                user_id=current_user.id,
                payload_dict=payload.model_dump()
            )
        )
        logger.info(f"[trigger_agent_async] Background task spawned asynchronously for task {new_task.id}")

        logger.info(f"[trigger_agent_async] Response returned successfully for task {new_task.id}")
        return {
            "task_id": new_task.id,
            "conversation_id": conversation.id,
            "status": "QUEUED",
            "message": "Agent started. Connect to SSE stream for updates."
        }

    except Exception as e:
        # ---------- EXCEPTION HANDLING ----------
        traceback.print_exc()
        logger.error(f"[trigger_agent_async] EXCEPTION: {e}")
        logger.error(f"[trigger_agent_async] Traceback: {traceback.format_exc()}")
        raise

@router.get("/task/{task_id}/status", response_model=AgentTaskResponse)
async def get_task_status_snapshot(
    task_id: UUID, 
    db: AsyncSession = Depends(get_async_db), 
    current_user: User = Depends(get_current_user)
):
    task = await get_task_by_id_async(db, task_id, current_user.id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
        
    response_message = ""
    if task.status == "COMPLETED" and task.final_report:
        response_message = task.final_report.get("message", "")

    return AgentTaskResponse(
        task_id=task.id, 
        status=task.status, 
        conversation_id=task.conversation_id, 
        message=response_message
    )

@router.get("/task/{task_id}/result", response_model=AgentTaskResultResponse)
async def get_task_result(
    task_id: UUID, 
    db: AsyncSession = Depends(get_async_db), 
    current_user: User = Depends(get_current_user)
):
    task = await get_task_by_id_async(db, task_id, current_user.id)
    if not task:
         raise HTTPException(status_code=404, detail="Task not found")
         
    return AgentTaskResultResponse(
        task_id=task.id, 
        status=task.status, 
        created_at=task.created_at, 
        result=task.final_report
    )


# =========================================================
# 📎 5. DOCUMENT UPLOAD (PDF/CSV/DOCX/XLSX/TXT/JSON)
# =========================================================

# Max file size: 20 MB
MAX_UPLOAD_SIZE = 20 * 1024 * 1024

ALLOWED_UPLOAD_TYPES = {
    "application/pdf",
    "text/csv",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
    "application/json",
    # Images
    "image/jpeg",
    "image/png",
    "image/webp",
    # Some browsers may send csv as this:
    "application/octet-stream",
}

ALLOWED_EXTENSIONS = {"pdf", "csv", "xlsx", "xls", "docx", "txt", "json", "jpg", "jpeg", "png", "webp"}


@router.post("/upload-document", status_code=status.HTTP_202_ACCEPTED)
async def upload_document_for_agent(
    file: UploadFile = File(...),
    ad_account_id: str = Form(...),
    conversation_id: Optional[int] = Form(None),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(verify_trial_active),
):
    """
    Upload a document (PDF, CSV, DOCX, XLSX, TXT, JSON) for the AI agent
    to parse, understand, and act on.

    The agent will:
    1. Parse the file and extract all content.
    2. Use the LLM to understand what the document contains.
    3. Present a summary + proposed actions for user verification.
    4. Execute actions only after user confirms.

    Returns task_id and conversation_id for SSE stream tracking.
    """
    # --- 1. Validate file extension ---
    filename = file.filename or "uploaded_file"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unsupported file type '.{ext}'. "
                f"Supported: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
            ),
        )

    # --- 2. Read and validate size ---
    file_bytes = await file.read()
    if len(file_bytes) > MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File size ({len(file_bytes)} bytes) exceeds the 20 MB limit.",
        )

    if len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded file is empty.",
        )

    # --- 3. Parse and Persist (Production Logic) ---
    doc_service = DocumentService(db)
    doc_entry = await doc_service.process_document(
        user_id=current_user.id,
        file_bytes=file_bytes,
        filename=filename,
        content_type=file.content_type
    )

    if doc_entry.status == "FAILED" and not doc_entry.raw_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not read file: {doc_entry.error_message}",
        )

    logger.info(
        f"[UploadDocument] Persisted '{filename}' to DB (ID: {doc_entry.id}) and S3. "
        f"{len(doc_entry.raw_text or '')} chars extracted."
    )

    # --- 4. Create / get conversation ---
    conversation = await chat_service.get_or_create_conversation_async(
        db, current_user, conversation_id
    )

    # --- 5. Save user message indicating a file upload ---
    upload_message = (
        f"I've uploaded a file: {filename} ({doc_entry.file_type}). "
        f"Please analyze it and tell me what you found."
    )
    await chat_service.add_message_to_conversation_async(
        db, current_user, conversation.id, "user", upload_message
    )

    # --- 6. Create tracking task (Automatically deducts DOCUMENT credits) ---
    new_task = await agent_task_service.create_task_async(
        db,
        user_id=current_user.id,
        conversation_id=conversation.id,
        status="QUEUED",
        task_type="DOCUMENT",
        ad_account_id=ad_account_id
    )

    # --- 7. Build payload with document data ---
    payload_dict = {
        "requirement": upload_message,
        "ad_account_id": ad_account_id,
        "conversation_id": conversation.id,
        "config": {},
        "meta_ads_data": [],
        # Document-specific fields
        "uploaded_document_text": doc_entry.raw_text,
        "uploaded_document_id": doc_entry.id,
        "uploaded_document_metadata": {
            "filename": doc_entry.filename,
            "file_type": doc_entry.file_type,
            "s3_url": doc_entry.s3_url,
            # Pass intelligence directly to skip re-analysis in agent
            "intelligence": doc_entry.intelligence_json,
        },
        "uploaded_image_b64": (doc_entry.intelligence_json or {}).get("image_b64") if doc_entry.file_type == "image" else None,
    }

    # --- 8. Fire background task ---
    background_tasks.add_task(
        run_background_integrated_flow,
        task_id=new_task.id,
        conversation_id=conversation.id,
        user_id=current_user.id,
        payload_dict=payload_dict,
    )

    logger.info(
        f"[UploadDocument] ✅ Task {new_task.id} queued for "
        f"document '{filename}' (user={current_user.id})"
    )

    return {
        "task_id": new_task.id,
        "conversation_id": conversation.id,
        "status": "QUEUED",
        "file_type": doc_entry.file_type,
        "message": (
            f"Document '{filename}' received and being analyzed. "
            f"Connect to SSE stream for updates."
        ),
    }


# =========================================================
# 🚀 6. DIRECT DOCUMENT → CAMPAIGN (synchronous, mirrors URL flow)
# =========================================================

@router.post("/generate-campaign-from-document", status_code=status.HTTP_200_OK)
async def generate_campaign_from_document_direct(
    file: UploadFile = File(...),
    ad_account_id: str = Form(...),
    total_overall_budget: Optional[float] = Form(None),
    currency_code: str = Form("INR"),
    location: Optional[str] = Form(None),
    target_audience: Optional[str] = Form(None),
    creative_preference: Optional[str] = Form(None),
    objective: Optional[str] = Form(None),
    adset_count: Optional[int] = Form(None),
    ads_per_set: Optional[int] = Form(None),
    num_ad_sets: Optional[int] = Form(None),
    num_ads_per_ad_set: Optional[int] = Form(None),
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(verify_trial_active),
):
    """
    Synchronous document-to-campaign endpoint that mirrors the URL-based
    /api/generate-campaign flow.

    1. Parses the uploaded file (PDF/DOCX/TXT/CSV/XLSX/JSON)
    2. Runs the document intelligence analysis
    3. Generates a full campaign structure immediately
    4. Returns { status, generated } — same shape as /api/generate-campaign

    The frontend can feed this directly into the RightSidebar campaign preview.
    """
    from services.meta.campaign_generator import generate_campaign_from_document
    from services.extraction.document_intelligence import analyze_document

    filename = file.filename or "uploaded_file"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported file type '.{ext}'. Supported: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    file_bytes = await file.read()
    if len(file_bytes) > MAX_UPLOAD_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large (max 20 MB).",
        )
    if len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded file is empty.",
        )

    # 1. Parse & persist the document
    doc_service = DocumentService(db)
    doc_entry = await doc_service.process_document(
        user_id=current_user.id,
        file_bytes=file_bytes,
        filename=filename,
        content_type=file.content_type,
    )
    if doc_entry.status == "FAILED" and not doc_entry.raw_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not read file: {doc_entry.error_message}",
        )

    # 2. Run document intelligence (if not already cached)
    intelligence = doc_entry.intelligence_json or {}
    if not intelligence:
        understanding = await analyze_document(
            raw_text=doc_entry.raw_text or "",
            filename=doc_entry.filename,
            file_type=doc_entry.file_type,
            metadata={},
        )
        intelligence = understanding.model_dump()

    # For image uploads, inject image_b64 into intelligence for vision LLM extraction
    if doc_entry.file_type in ("jpg", "jpeg", "png", "webp", "image") and "image_b64" not in intelligence:
        import base64
        intelligence["image_b64"] = base64.b64encode(file_bytes).decode("utf-8")

    logger.info(
        f"[DocCampaign] Intelligence ready for '{filename}': "
        f"type={intelligence.get('document_type')}, "
        f"intents={intelligence.get('detected_intents', [])}"
    )

    # 4. Generate campaign directly (no agent, no SSE)
    try:
        final_adset_count = adset_count if adset_count is not None else num_ad_sets
        final_ads_per_set = ads_per_set if ads_per_set is not None else num_ads_per_ad_set

        generated = await generate_campaign_from_document(
            doc_id=doc_entry.id,
            intelligence=intelligence,
            raw_text=doc_entry.raw_text or "",
            audience=target_audience,
            total_budget=total_overall_budget,
            location=location,
            creative_preference=creative_preference,
            objective=objective,
            currency_code=currency_code,
            adset_count=final_adset_count,
            ads_per_set=final_ads_per_set,
        )
    except Exception as e:
        logger.error(f"[DocCampaign] Generation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Campaign generation failed: {str(e)}",
        )

    return {
        "status": "success",
        "generated": generated,
    }