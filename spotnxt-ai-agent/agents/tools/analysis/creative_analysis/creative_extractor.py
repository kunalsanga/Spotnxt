import asyncio
import logging
import uuid
from typing import List, Dict, Any

# --- App Imports ---
from agents.state import AgentState
from db.session import AsyncSessionLocal # Use the factory to create fresh sessions
from agents.tools.analysis.creative_analysis.visual_intelligence import VisualIntelligenceService

logger = logging.getLogger(__name__)

# --- HELPER: Single Task Wrapper (Concurrency Safe) ---
async def _analyze_single_creative_safe(creative: Dict[str, Any], task_id: str) -> Dict[str, Any]:
    """
    Wrapper to process ONE creative in its own isolated DB session.
    This makes it safe to run in parallel using asyncio.gather().
    """
    
    # 1. Identify the URL (Meta often has different keys)
    # Adjust these keys based on your actual Meta API response
    # Also determine asset type based on which field provided the URL
    asset_type_hint = None
    if creative.get("video_url"):
        meta_url = creative["video_url"]
        asset_type_hint = "video"
    elif creative.get("image_url"):
        meta_url = creative["image_url"]
        asset_type_hint = "image"
    elif creative.get("thumbnail_url"):
        meta_url = creative["thumbnail_url"]
        asset_type_hint = "image"  # thumbnails are always images
    else:
        meta_url = None
    
    creative_id = creative.get("id") or creative.get("ad_id")

    # --- DEBUG: Log what we found ---
    ad_name = creative.get("ad_name") or creative.get("name") or "Unknown"
    logger.info(f"🔍 [EXTRACTOR] Creative '{ad_name}' (id={creative_id}): "
                f"video_url={'YES' if creative.get('video_url') else 'NO'}, "
                f"image_url={'YES' if creative.get('image_url') else 'NO'}, "
                f"thumbnail_url={'YES' if creative.get('thumbnail_url') else 'NO'}, "
                f"meta_url={'SET' if meta_url else 'MISSING'}, "
                f"asset_type_hint={asset_type_hint}")

    # If no URL or ID, return original creative without changes
    if not meta_url or not creative_id:
        logger.warning(f"⚠️ [EXTRACTOR] SKIPPING creative '{ad_name}': "
                       f"meta_url={'MISSING' if not meta_url else 'OK'}, "
                       f"creative_id={'MISSING' if not creative_id else 'OK'}. "
                       f"Available keys: {list(creative.keys())}")
        return creative

    # 2. Open a dedicated DB session for this specific task
    async with AsyncSessionLocal() as session:
        try:
            # Initialize the service with this isolated session
            visual_service = VisualIntelligenceService(db=session)
            
            # Run the S3 Upload + AI Analysis
            result = await visual_service.process_single_creative(
                meta_url=meta_url,
                creative_id=creative_id,
                task_id=task_id,
                creative_data=creative,
                asset_type_hint=asset_type_hint
            )
            
            # 3. Merge results back into the creative object
            # We preserve original data and add the new 'visual_analysis' block
            updated_creative = creative.copy()
            updated_creative["s3_url"] = result.get("s3_url")
            updated_creative["visual_analysis"] = result.get("visual_data")
            updated_creative["analysis_status"] = result.get("status")
            
            # If AI gave us a visual score, we can use it immediately
            if result.get("visual_data"):
                vis_data = result["visual_data"]
                if "visual_score" in vis_data:
                    updated_creative["ai_visual_score"] = vis_data["visual_score"]
                if "hook_rating" in vis_data:
                    updated_creative["ai_hook_rating"] = vis_data["hook_rating"]
                if "pacing_rating" in vis_data:
                    updated_creative["ai_pacing_rating"] = vis_data["pacing_rating"]
                # Deep video analysis fields
                if "frame_by_frame" in vis_data:
                    updated_creative["frame_by_frame"] = vis_data["frame_by_frame"]
                if "brand_reveal" in vis_data:
                    updated_creative["brand_reveal"] = vis_data["brand_reveal"]
                if "storytelling_arc" in vis_data:
                    updated_creative["storytelling_arc"] = vis_data["storytelling_arc"]
                if "specific_issues" in vis_data:
                    updated_creative["specific_issues"] = vis_data["specific_issues"]
                if "text_overlays_detected" in vis_data:
                    updated_creative["text_overlays_detected"] = vis_data["text_overlays_detected"]
                if "framework_alignment" in vis_data:
                    updated_creative["framework_alignment"] = vis_data["framework_alignment"]
                
            return updated_creative

        except Exception as e:
            logger.error(f"⚠️ Error processing creative {creative_id}: {e}")
            # Return original so we don't lose the creative entirely
            creative["error"] = str(e)
            return creative

# --- MAIN NODE: The Coordinator ---

# RENAMED from 'run_creative_analysis' to 'extract_creatives_node' to match audit.py import
async def extract_creatives_node(state: AgentState) -> AgentState:
    """
    Executes PARALLEL visual analysis for all creatives in the state.
    """
    logger.info("🚀 [EXECUTOR] Starting Parallel Creative Analysis...")
    logger.info(f"🔍 [DEBUG] State keys available: {list(state.keys())}")
    
    # 1. Get Creatives
    # We support both 'creatives' (extracted list) or 'ads_with_creatives' (raw)
    creatives = state.get("creatives") or []
    logger.info(f"🔍 [DEBUG] Creatives in state: {len(creatives) if isinstance(creatives, list) else 'NOT A LIST'}")
    logger.info(f"🔍 [DEBUG] Creatives type: {type(creatives)}")
    
    if not creatives:
        logger.warning(f"⚠️ [EXTRACTOR] No creatives found in state. State keys: {list(state.keys())}")
        logger.warning(f"⚠️ [EXTRACTOR] Returning state unchanged")
        return state

    # Ensure we have a Task ID (required for the DB record)
    task_id = state.get("task_id")
    if not task_id:
        # Auto-generate task_id if missing - required for DB records
        task_id = str(uuid.uuid4())
        logger.warning(f"⚠️ [EXTRACTOR] Auto-generated task_id: {task_id} (may cause FK violation)")
    else:
        logger.info(f"✅ [EXTRACTOR] Using task_id from state: {task_id}")

    # 2. Create Parallel Tasks
    # We map the helper function to every creative in the list
    tasks = [
        _analyze_single_creative_safe(c, task_id) 
        for c in creatives
    ]

    # 3. Execute in Parallel (The Speed Boost)
    # asyncio.gather runs them all at the same time
    logger.info(f"⚡ Analyzing {len(tasks)} creatives in parallel...")
    processed_creatives = await asyncio.gather(*tasks)

    # 4. Update State
    new_state = state.copy()
    new_state["creatives"] = processed_creatives
    
    logger.info("✅ [EXECUTOR] Analysis Complete.")
    return new_state
