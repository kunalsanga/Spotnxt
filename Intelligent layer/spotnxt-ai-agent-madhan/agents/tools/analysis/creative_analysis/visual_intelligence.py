import logging
import json
import os
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

# --- Internal Imports ---
from services.external_storage import store_asset_from_meta_url
from services.llm import LLMService
from services.video_processor import VideoProcessor
from models.meta.creative_asset import CreativeAssetAnalysis, AnalysisStatus, AssetType

logger = logging.getLogger(__name__)

# System Prompt for the Vision Model (GPT-4o) - IMAGES
VISUAL_ANALYSIS_SYSTEM_PROMPT = """
You are a senior Meta Ads Creative Strategist. 
Analyze the provided ad creative image visually based on the AIDA framework (Attention, Interest, Desire, Action).

Return your analysis in strict JSON format with the following structure:
{
    "visual_score": <integer 0-100>,
    "hook_rating": <"Strong" | "Weak" | "Average">,
    "framework_alignment": {
        "attention": "<observation about colors/contrast/hook>",
        "interest": "<observation about the main subject/product>",
        "desire": "<observation about benefits/social proof shown>",
        "action": "<observation about the CTA visibility>"
    },
    "text_in_image": "<transcribe any visible text overlay>",
    "design_issues": ["<issue 1>", "<issue 2>"]
}
"""

# System Prompt for the Vision Model (GPT-4o) - VIDEO
VIDEO_ANALYSIS_SYSTEM_PROMPT = """
You are an expert Meta Ads Video Analyst. You are given 5 key frames extracted from a video ad at 0%, 25%, 50%, 75%, and 100% of the video duration. Each frame is labeled with its position (Frame 1 = opening, Frame 5 = ending).

Your job is to analyze EXACTLY what you see in each frame — do NOT guess or hallucinate. Describe the actual visual content, colors, text overlays, people, products, logos, and transitions you observe.

IMPORTANT RULES:
1. TRANSCRIBE every piece of text you see in any frame — word for word.
2. DESCRIBE the actual visual content (people, objects, scenes, colors, animations) — not abstract interpretations.
3. Note EXACTLY which frame the brand name/logo first appears in.
4. Identify the storytelling arc: what story is being told across the 5 frames?
5. Be SPECIFIC about issues — not vague. Say "Brand name 'X' only appears in Frame 5 (last second)" not "logo could be more visible".
6. Evaluate the HOOK (Frame 1): Does it create curiosity or urgency to keep watching?
7. Evaluate the CTA: Is there a clear call-to-action? In which frame?

Return your analysis in strict JSON format:
{
    "visual_score": <integer 0-100>,
    "hook_rating": <"Strong" | "Weak" | "Average">,
    "pacing_rating": <"Fast" | "Slow" | "Good">,
    "frame_by_frame": {
        "frame_1_opening": "<Describe EXACTLY what you see: scene, text overlays, colors, people, objects>",
        "frame_2_early": "<Same level of detail>",
        "frame_3_middle": "<Same level of detail>",
        "frame_4_late": "<Same level of detail>",
        "frame_5_ending": "<Same level of detail>"
    },
    "text_overlays_detected": ["<exact text from frame 1>", "<exact text from frame 2>", "...all text found"],
    "brand_reveal": {
        "brand_name": "<brand name if visible>",
        "first_appears_in": "<frame number where brand/logo first appears>",
        "is_too_late": <true if brand only appears in last frame>
    },
    "storytelling_arc": "<Describe the narrative flow: what story is told from Frame 1 to Frame 5?>",
    "framework_alignment": {
        "attention": "<Is Frame 1 scroll-stopping? What makes it grab or fail to grab attention?>",
        "interest": "<Do Frames 2-3 build curiosity or explain a benefit?>",
        "desire": "<Is there a clear reason to want the product/service?>",
        "action": "<Is there a clear CTA? What does it say? Which frame?>"
    },
    "key_elements": ["<specific visual element 1>", "<specific visual element 2>"],
    "specific_issues": [
        {
            "issue": "<specific, actionable problem>",
            "frame": "<which frame(s) this affects>",
            "fix": "<concrete suggestion to fix it>"
        }
    ],
    "design_issues": ["<visual/design problem 1>", "<visual/design problem 2>"]
}
"""

class VisualIntelligenceService:
    def __init__(self, db: AsyncSession):
        self.db = db
        # Use a vision-capable model for image/video analysis
        # Priority: AZURE_VISION_MODEL_DEPLOYMENT > AZURE_POWERFUL_MODEL_DEPLOYMENT > AZURE_FAST_MODEL_DEPLOYMENT
        vision_model = (
            os.getenv("AZURE_VISION_MODEL_DEPLOYMENT")
            or os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT")
            or os.getenv("AZURE_FAST_MODEL_DEPLOYMENT")
        )
        self.llm = LLMService(deployment_name=vision_model, temperature=1.0)
        logger.info(f"👁️ [VISUAL_INTEL] Using vision model: {vision_model}")

    async def process_single_creative(self, meta_url: str, creative_id: str, task_id: str, creative_data: Dict[str, Any] = {}, asset_type_hint: str = None) -> Dict[str, Any]:
        """
        Orchestrates the full pipeline for ONE creative:
        1. Upload to S3
        2. Visual AI Analysis (Image or Video)
        3. DB Record Creation/Update
        
        Args:
            asset_type_hint: "video" or "image" if known from Meta API fields.
        """
        logger.info(f"👁️ [VISUAL_INTEL] ═══════════════════════════════════════")
        logger.info(f"👁️ [VISUAL_INTEL] Processing creative {creative_id}...")
        logger.info(f"👁️ [VISUAL_INTEL] Asset type hint: {asset_type_hint or 'NONE'}")

        # 1. Upload to S3 (Your existing logic)
        try:
            s3_url, asset_type = await store_asset_from_meta_url(meta_url, creative_id, asset_type_hint=asset_type_hint)
        except Exception as e:
            logger.error(f"❌ S3 Upload failed for {creative_id}: {e}")
            return {"error": "Upload Failed", "details": str(e)}

        # 2. Prepare DB Record
        # Check if exists first to avoid duplicates
        result = await self.db.execute(
            select(CreativeAssetAnalysis).where(CreativeAssetAnalysis.storage_url == s3_url)
        )
        existing_record = result.scalars().first()

        if existing_record:
            analysis_record = existing_record
        else:
            analysis_record = CreativeAssetAnalysis(
                task_id=task_id,
                storage_url=s3_url,
                asset_type=asset_type,
                status=AnalysisStatus.PROCESSING
            )
            self.db.add(analysis_record)
            await self.db.commit() # Commit to get ID
            await self.db.refresh(analysis_record)

        # 3. Run AI Visual Analysis
        ai_result = {}
        try:
            logger.info(f"👁️ [VISUAL_INTEL] Asset type detected: {asset_type}")
            
            if asset_type == AssetType.IMAGE:
                logger.info(f"🖼️ [VISUAL_INTEL] Analysis mode: SINGLE IMAGE")
                logger.info(f"🖼️ [VISUAL_INTEL]   → Sending image URL to GPT-4o for visual analysis")
                ai_result = await self._analyze_image_with_llm(s3_url)
                logger.info(f"🖼️ [VISUAL_INTEL]   → Image analysis complete. Score: {ai_result.get('visual_score', 'N/A')}")
                
            elif asset_type == AssetType.VIDEO:
                logger.info(f"🎥 [VISUAL_INTEL] ────────────────────────────────")
                logger.info(f"🎥 [VISUAL_INTEL] Analysis mode: VIDEO (Frame-by-Frame)")
                logger.info(f"🎥 [VISUAL_INTEL] Pipeline: Download → Extract Frames → Send to GPT-4o")
                logger.info(f"🎥 [VISUAL_INTEL] ────────────────────────────────")
                
                # 1. Extract Frames
                logger.info(f"🎥 [VISUAL_INTEL] Phase 1: Extracting key frames from video...")
                frames = await VideoProcessor.extract_frames_as_base64(meta_url) # Use meta_url to download, s3_url is for storage
                
                if not frames:
                     logger.warning(f"⚠️ [VISUAL_INTEL] Phase 1 FAILED: No frames extracted for {creative_id}")
                     ai_result = {"error": "Frame extraction failed"}
                     analysis_record.status = AnalysisStatus.FAILED
                else:
                    logger.info(f"🎥 [VISUAL_INTEL] Phase 1 SUCCESS: {len(frames)} frames extracted")
                    logger.info(f"🎥 [VISUAL_INTEL] Phase 2: Sending {len(frames)} frames to GPT-4o for multi-frame analysis...")
                    # 2. Analyze with LLM
                    ai_result = await self._analyze_video_with_llm(frames, creative_data)
                    logger.info(f"🎥 [VISUAL_INTEL] Phase 2 COMPLETE: AI analysis returned")
                    logger.info(f"🎥 [VISUAL_INTEL]   Visual Score: {ai_result.get('visual_score', 'N/A')}")
                    logger.info(f"🎥 [VISUAL_INTEL]   Hook Rating: {ai_result.get('hook_rating', 'N/A')}")
                    logger.info(f"🎥 [VISUAL_INTEL]   Pacing Rating: {ai_result.get('pacing_rating', 'N/A')}")
                    logger.info(f"🎥 [VISUAL_INTEL]   Key Elements: {ai_result.get('key_elements', [])}")
                    logger.info(f"🎥 [VISUAL_INTEL]   Design Issues: {ai_result.get('design_issues', [])}")
            
            analysis_record.analysis_result = ai_result
            analysis_record.status = AnalysisStatus.COMPLETED

        except Exception as e:
            logger.error(f"❌ AI Analysis failed for {creative_id}: {e}")
            analysis_record.error_message = str(e)
            analysis_record.status = AnalysisStatus.FAILED

        # 4. Final Save
        await self.db.commit()
        await self.db.refresh(analysis_record)

        return {
            "id": str(analysis_record.id),
            "s3_url": s3_url,
            "visual_data": ai_result,
            "status": analysis_record.status
        }

    async def _analyze_image_with_llm(self, image_url: str) -> Dict[str, Any]:
        """
        Sends the S3 Image URL to Azure OpenAI GPT-4o for analysis.
        """
        logger.debug(f"🧠 Sending image to AI: {image_url}")

        # Construct the Vision Payload
        messages = [
            {"role": "system", "content": VISUAL_ANALYSIS_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Analyze this ad creative."},
                    {"type": "image_url", "image_url": {"url": image_url}}
                ]
            }
        ]

        response_wrapper = await self.llm.predict_messages(messages)
        return self._parse_llm_json(response_wrapper.content)

    async def _analyze_video_with_llm(self, frames: list[str], context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Analyzes video frames using GPT-4o with dynamic prompting.
        """
        logger.info(f"🧠 [VIDEO_LLM] ════════════════════════════════════════")
        logger.info(f"🧠 [VIDEO_LLM] GPT-4o VIDEO ANALYSIS")
        logger.info(f"🧠 [VIDEO_LLM] ════════════════════════════════════════")
        logger.info(f"🧠 [VIDEO_LLM] Frames to analyze: {len(frames)}")
        
        # --- DYNAMIC PROMPTING STRATEGY ---
        objective = context.get("objective", "UNKNOWN")
        ctr = context.get("ctr")
        ad_name = context.get("name") or context.get("ad_name", "Unknown")
        
        logger.info(f"🧠 [VIDEO_LLM] Context:")
        logger.info(f"🧠 [VIDEO_LLM]   Ad Name: {ad_name}")
        logger.info(f"🧠 [VIDEO_LLM]   Objective: {objective}")
        logger.info(f"🧠 [VIDEO_LLM]   CTR: {ctr}")
        
        dynamic_instruction = ""
        
        if objective and "CONVERSIONS" in objective:
            dynamic_instruction += "\nCONTEXT: This is a SALES/CONVERSION ad. Focus heavily on: Is the product shown early? Is the offer clear? Is there a strong CTA?"
            logger.info(f"🧠 [VIDEO_LLM]   Dynamic prompt: +CONVERSION focus")
        elif objective and "BRAND" in objective:
            dynamic_instruction += "\nCONTEXT: This is a BRAND AWARENESS ad. Focus on: Is the logo visible? Is the storytelling emotional and engaging?"
            logger.info(f"🧠 [VIDEO_LLM]   Dynamic prompt: +BRAND AWARENESS focus")
        else:
            logger.info(f"🧠 [VIDEO_LLM]   Dynamic prompt: Standard analysis (no objective-specific focus)")
            
        if ctr and float(ctr or 0) < 1.0:
            dynamic_instruction += "\nPERFORMANCE NOTE: This ad has a LOW CTR (<1%). Pay special attention to the FIRST FRAME (the hook). Why is it failing to stop the scroll?"
            logger.info(f"🧠 [VIDEO_LLM]   Dynamic prompt: +LOW CTR warning (hook analysis priority)")
        
        final_prompt = VIDEO_ANALYSIS_SYSTEM_PROMPT + dynamic_instruction
        
        # Construct Multi-Modal Payload with labeled frames
        frame_labels = [
            "Frame 1 (OPENING - 0% of video, first thing viewers see)",
            "Frame 2 (EARLY - 25% of video)",
            "Frame 3 (MIDDLE - 50% of video)",
            "Frame 4 (LATE - 75% of video)",
            "Frame 5 (ENDING - 100% of video, last thing viewers see)"
        ]
        
        user_content = [{"type": "text", "text": f"Analyze these {len(frames)} key frames extracted from a video ad. Each frame is labeled with its position in the video timeline. Describe EXACTLY what you see in each frame — transcribe all text, identify all visual elements, and note when the brand/logo appears."}]
        
        for i, frame_base64 in enumerate(frames):
            # Add a text label before each frame
            label = frame_labels[i] if i < len(frame_labels) else f"Frame {i+1}"
            user_content.append({"type": "text", "text": label})
            user_content.append({
                "type": "image_url",
                "image_url": {
                    "url": frame_base64,
                    "detail": "auto"  # Use auto for accurate text reading and visual detail
                }
            })
            logger.info(f"🧠 [VIDEO_LLM]   Attached {label} (detail=auto)")
            
        logger.info(f"🧠 [VIDEO_LLM] Sending {len(user_content)} content items to GPT-4o (1 text + {len(frames)} images)...")
        
        messages = [
            {"role": "system", "content": final_prompt},
            {"role": "user", "content": user_content}
        ]
        
        response_wrapper = await self.llm.predict_messages(messages)
        result = self._parse_llm_json(response_wrapper.content)
        
        logger.info(f"🧠 [VIDEO_LLM] ────────────────────────────────")
        logger.info(f"🧠 [VIDEO_LLM] GPT-4o RESPONSE SUMMARY:")
        if "error" in result:
            logger.warning(f"🧠 [VIDEO_LLM]   ⚠️ Error: {result.get('error')}")
        else:
            logger.info(f"🧠 [VIDEO_LLM]   Visual Score: {result.get('visual_score', 'N/A')}/100")
            logger.info(f"🧠 [VIDEO_LLM]   Hook Rating: {result.get('hook_rating', 'N/A')}")
            logger.info(f"🧠 [VIDEO_LLM]   Pacing: {result.get('pacing_rating', 'N/A')}")
            
            # Frame-by-frame breakdown
            fbf = result.get('frame_by_frame', {})
            if fbf:
                logger.info(f"🧠 [VIDEO_LLM]   Frame-by-Frame Breakdown:")
                for frame_key, desc in fbf.items():
                    logger.info(f"🧠 [VIDEO_LLM]     {frame_key}: {str(desc)[:120]}...")
            
            # Text overlays detected
            texts = result.get('text_overlays_detected', [])
            if texts:
                logger.info(f"🧠 [VIDEO_LLM]   Text Overlays Found: {texts}")
            
            # Brand reveal
            brand = result.get('brand_reveal', {})
            if brand:
                logger.info(f"🧠 [VIDEO_LLM]   Brand: '{brand.get('brand_name', 'N/A')}' first in {brand.get('first_appears_in', 'N/A')} | Too late: {brand.get('is_too_late', 'N/A')}")
            
            # Storytelling
            arc = result.get('storytelling_arc', '')
            if arc:
                logger.info(f"🧠 [VIDEO_LLM]   Storytelling Arc: {str(arc)[:150]}...")
            
            # AIDA / Framework alignment
            aida = result.get('framework_alignment', {})
            if aida:
                logger.info(f"🧠 [VIDEO_LLM]   AIDA Breakdown:")
                for k, v in aida.items():
                    logger.info(f"🧠 [VIDEO_LLM]     {k}: {str(v)[:100]}")
            
            # Specific issues with fixes
            issues = result.get('specific_issues', [])
            if issues:
                logger.info(f"🧠 [VIDEO_LLM]   Specific Issues ({len(issues)}):")
                for issue in issues:
                    logger.info(f"🧠 [VIDEO_LLM]     ❌ {issue.get('issue', 'N/A')} [Frame: {issue.get('frame', 'N/A')}] → Fix: {issue.get('fix', 'N/A')}")
            
            logger.info(f"🧠 [VIDEO_LLM]   Key Elements: {result.get('key_elements', [])}")
            logger.info(f"🧠 [VIDEO_LLM]   Design Issues: {result.get('design_issues', [])}")
        logger.info(f"🧠 [VIDEO_LLM] ════════════════════════════════════════")
        
        return result

    def _parse_llm_json(self, raw_content: str) -> Dict[str, Any]:
        """Helper to safely parse LLM JSON response"""
        clean_json = raw_content.replace("```json", "").replace("```", "").strip()
        try:
            return json.loads(clean_json)
        except json.JSONDecodeError:
            logger.warning(f"⚠️ Failed to parse JSON from AI. Raw: {raw_content}")
            return {"raw_analysis": raw_content, "error": "JSON Parsing Failed"}