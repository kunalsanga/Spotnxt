from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, status
from sqlalchemy.orm import Session
from uuid import uuid4

# Import SessionLocal to create independent DB sessions for background workers
from db.session import get_db, SessionLocal 
from models.meta.async_job import AsyncJob
from models.user import User
from api.routes.auth import get_current_user 
from schemas.meta.video_ads import VideoGenerationRequest, AsyncJobResponse, JobStatusResponse, VideoScriptRequest, VideoScriptResponse

from agents.tools.creative.video_ads.orchestrator import VideoDirectorOrchestrator
from agents.tools.creative.video_ads.director_llm import generate_cinematic_plan

router = APIRouter()

@router.post("/meta/video-ads/generate-script", response_model=VideoScriptResponse, status_code=status.HTTP_200_OK)
async def generate_video_script(
    request: VideoScriptRequest,
    current_user: User = Depends(get_current_user)
):
    """
    Accepts the AI-generated ad data and calls the LLM Director to generate 
    the cinematic video script. Returns the script JSON for user review/editing
    before triggering actual video generation.
    """
    try:
        # Build product_details from the ad data
        product_details = (
            f"Ad Name: {request.ad_name}\n"
            f"Headline: {request.ad_copy.headline}\n"
            f"Primary Text: {request.ad_copy.primary_text}\n"
            f"Description: {request.ad_copy.description}\n"
            f"Visual Direction: {request.image_prompt}\n"
            f"Call to Action: {request.creative.call_to_action}\n"
            f"Landing Page: {request.creative.destination_url}"
        )

        # Build hook_direction from the ad's emotional/psychological data
        hook_direction = (
            f"Hook: {request.hook}\n"
            f"Copy Angle: {request.copy_angle}\n"
            f"Pain Point: {request.pain_point}\n"
            f"Ad Reasoning: {request.ad_reasoning}"
        )

        # Build target_audience dict
        if request.target_audience:
            target_audience = request.target_audience.model_dump()
        else:
            # Default fallback if target_audience not provided at ad level
            target_audience = {
                "interests": "General",
                "age": "18-65",
                "gender": "All",
                "geography": "Global"
            }

        # Call the LLM Director
        payload_dict = generate_cinematic_plan(
            ad_set_id=request.ad_name,
            product_details=product_details,
            target_audience=target_audience,
            hook_direction=hook_direction,
            user_idea=request.user_idea,
            storyboard_image_b64=request.storyboard_image_b64
        )
        return VideoScriptResponse(**payload_dict)

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate video script: {str(e)}"
        )

def execute_video_generation_task(job_id: str, request: VideoGenerationRequest):
    """
    Background worker function with an isolated DB session.
    """
    db = SessionLocal() 
    
    try:
        job = db.query(AsyncJob).filter(AsyncJob.id == int(job_id)).first()
        if job:
            job.status = "RUNNING"
            db.commit()

        orchestrator = VideoDirectorOrchestrator()
        final_video_url = orchestrator.execute_pipeline(
            ad_set_id=request.ad_set_id,
            product_details=request.product_details,
            target_audience=request.target_audience.model_dump(),
            hook_direction=request.hook_direction
        )

        if job:
            job.status = "SUCCESS"
            job.result_json = {"video_url": final_video_url}
            db.commit()

    except Exception as e:
        print(f"❌ Background Task Failed: {str(e)}")
        job = db.query(AsyncJob).filter(AsyncJob.id == int(job_id)).first()
        if job:
            job.status = "FAILED"
            job.error_message = str(e)
            db.commit()
            
    finally:
        db.close()


@router.post("/meta/video-ads/generate", response_model=AsyncJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def request_video_generation(
    request: VideoGenerationRequest, 
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Ingests the creative parameters, creates a job, and delegates to the Agent Army.
    """
    new_job = AsyncJob(
        user_id=current_user.id,
        job_type="VIDEO_AD_GENERATION",
        status="PENDING",
        related_entity_id=request.ad_set_id
    )
    db.add(new_job)
    db.commit()
    db.refresh(new_job)

    job_id = str(new_job.id)
    background_tasks.add_task(execute_video_generation_task, job_id, request)

    return AsyncJobResponse(
        job_id=job_id,
        status="PENDING",
        message="Video Director Agent has been deployed. Cinematic generation in progress."
    )

def execute_video_generation_from_script_task(job_id: str, request: VideoScriptResponse):
    """
    Background worker that bypasses the LLM and just renders the provided script.
    """
    db = SessionLocal() 
    
    try:
        job = db.query(AsyncJob).filter(AsyncJob.id == int(job_id)).first()
        if job:
            job.status = "RUNNING"
            db.commit()

        orchestrator = VideoDirectorOrchestrator()
        
        final_video_url = orchestrator.execute_pipeline_from_script(
            payload_dict=request.model_dump(),
            ad_set_id=request.ad_set_id
        )

        if job:
            job.status = "SUCCESS"
            job.result_json = {"video_url": final_video_url}
            db.commit()

    except Exception as e:
        print(f"❌ Background Task Failed: {str(e)}")
        job = db.query(AsyncJob).filter(AsyncJob.id == int(job_id)).first()
        if job:
            job.status = "FAILED"
            job.error_message = str(e)
            db.commit()
            
    finally:
        db.close()

@router.post("/meta/video-ads/generate-from-script", response_model=AsyncJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def request_video_generation_from_script(
    request: VideoScriptResponse, 
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Accepts the fully structured (and potentially user-edited) cinematic script 
    and jumps straight to queueing Google Veo rendering jobs.
    """
    new_job = AsyncJob(
        user_id=current_user.id,
        job_type="VIDEO_AD_RENDER",
        status="PENDING",
        related_entity_id=request.ad_set_id
    )
    db.add(new_job)
    db.commit()
    db.refresh(new_job)

    job_id = str(new_job.id)
    background_tasks.add_task(execute_video_generation_from_script_task, job_id, request)

    return AsyncJobResponse(
        job_id=job_id,
        status="PENDING",
        message="Script accepted. Google Veo render farm is now queueing your shots."
    )


@router.get("/meta/video-ads/status/{job_id}", response_model=JobStatusResponse)
async def check_job_status(
    job_id: str, 
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Allows the frontend to poll for the video status.
    """
    # handle integer casting properly
    try:
        j_id = int(job_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid job ID format.")

    job = db.query(AsyncJob).filter(AsyncJob.id == j_id, AsyncJob.user_id == current_user.id).first()
    
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found")

    video_url = None
    if job.result_json and "video_url" in job.result_json:
        video_url = job.result_json["video_url"]

    return JobStatusResponse(
        job_id=str(job.id),
        status=job.status,
        video_url=video_url,
        error_details=job.error_message
    )