import asyncio
from sqlalchemy.orm import Session
from db.session import SessionLocal # <--- ADJUST THIS IMPORT to your project's DB session
from models.meta.creative_asset import CreativeAssetAnalysis, AnalysisStatus
from services.external_storage import store_asset_from_meta_url

async def extract_creative_assets(creatives: list, task_id: str = None) -> list:
    """
    Iterates over meta creatives, uploads to S3, and creates DB entries.
    """
    extracted_assets = []
    
    # We use a context manager to handle the DB session automatically
    # If your project uses async sessions (AsyncSession), this part needs 'async with'
    db: Session = SessionLocal() 
    
    try:
        for creative in creatives:
            # 1. Identify URL and ID
            # (Adjust keys based on actual Meta API response structure)
            # Determine asset type from which field provided the URL
            asset_type_hint = None
            if creative.get("video_url"):
                meta_url = creative["video_url"]
                asset_type_hint = "video"
            elif creative.get("image_url"):
                meta_url = creative["image_url"]
                asset_type_hint = "image"
            elif creative.get("thumbnail_url"):
                meta_url = creative["thumbnail_url"]
                asset_type_hint = "image"
            else:
                meta_url = None
            c_id = creative.get("id")

            if not meta_url:
                continue

            # 2. Upload to S3 (The heavy lifting)
            # We await here so we get the clean S3 URL before saving to DB
            try:
                s3_url, asset_type = await store_asset_from_meta_url(meta_url, c_id, asset_type_hint=asset_type_hint)
                
                # 3. Create DB Record
                new_asset = CreativeAssetAnalysis(
                    task_id=task_id, # Ensure your State passes this!
                    storage_url=s3_url,
                    asset_type=asset_type,
                    status=AnalysisStatus.PENDING
                )
                
                db.add(new_asset)
                db.commit() # Commit to get the ID
                db.refresh(new_asset)
                
                # 4. Store result as simple dict to avoid DetachedInstanceError
                extracted_assets.append({
                    "storage_url": new_asset.storage_url,
                    "asset_type": new_asset.asset_type
                })
                
            except Exception as e:
                print(f"Error processing creative {c_id}: {e}")
                # Continue loop even if one fails
                continue
                
    except Exception as e:
        print(f"Critical DB Error: {e}")
        db.rollback()
    finally:
        db.close()

    return extracted_assets

# --- Main Flow Update ---

import logging
import uuid

creative_exec_logger = logging.getLogger(__name__)

async def run_creative_analysis(state: dict) -> dict:
    """
    Executes CREATIVE analysis: uploads assets to S3 and prepares for AI scoring.
    
    CRITICAL: Must read 'creatives' key (not 'creatives_raw') as that's what
    fetch_ads_with_creatives_node returns.
    """
    creative_exec_logger.info("🎨 [CREATIVE EXECUTOR] Starting Creative Analysis Pipeline...")
    
    # ✅ FIXED: Read from 'creatives' key (matches fetch_ads_with_creatives_node output)
    creatives = state.get("creatives", [])
    task_id = state.get("task_id")
    
    # ✅ Auto-generate task_id if missing - required for DB records
    if not task_id:
        task_id = str(uuid.uuid4())
        creative_exec_logger.warning(f"⚠️ [CREATIVE EXECUTOR] Auto-generated task_id: {task_id} (may cause FK violation)")
    else:
        creative_exec_logger.info(f"✅ [CREATIVE EXECUTOR] Using task_id from state: {task_id}")
    
    creative_exec_logger.info(f"🎨 [CREATIVE EXECUTOR] Creatives received: {len(creatives) if creatives else 0}")
    
    if not creatives:
        creative_exec_logger.warning("⚠️ [CREATIVE EXECUTOR] No creatives in state, passing through unchanged")
        # Return state unchanged, preserving empty list
        return {"creatives": []}
    
    # Try to extract & store assets to S3
    try:
        extracted_db_objects = await extract_creative_assets(creatives, task_id=task_id)
        
        if extracted_db_objects:
            creative_exec_logger.info(f"✅ [CREATIVE EXECUTOR] Extracted {len(extracted_db_objects)} assets to S3")
            # Merge extracted data back into creatives
            for i, obj in enumerate(extracted_db_objects):
                if i < len(creatives):
                    creatives[i]["s3_url"] = obj.get("storage_url")
                    creatives[i]["asset_type"] = obj.get("asset_type")
        else:
            creative_exec_logger.info("ℹ️ [CREATIVE EXECUTOR] No assets extracted (no URLs found)")
            
    except Exception as e:
        creative_exec_logger.error(f"❌ [CREATIVE EXECUTOR] S3 extraction failed: {e}")
        # Continue anyway - don't lose creatives just because S3 failed
    
    creative_exec_logger.info(f"✅ [CREATIVE EXECUTOR] Passing {len(creatives)} creatives to next node")
    
    # ✅ CRITICAL: Return creatives in proper format for LangGraph state merging
    return {"creatives": creatives}