"""
Complete 9-Step Ingestion, Tagging, Vector Embedding & Refresh Orchestration Pipeline.

Orchestrates:
Step 1: Scrape raw competitor ads and normalize into staging table.
Step 2 & Diffing: Diff snapshot (new vs active vs vanished) & relative percentile ranking.
Step 3: Vision/LLM tagging pass returning fixed Enum JSON.
Step 4: Structural summary text construction.
Step 5: 1536-dim vector embedding generation & pgvector indexing.
Step 6: Aggregate rollup computation.
Step 7 & 8: Refresh loop scheduling & priority overrides.
"""

import asyncio
import hashlib
import logging
import re
from datetime import datetime
from typing import List, Dict, Any, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from scraper.meta_scraper import MetaAdsScraper
from db import AsyncSessionLocal
from models import (
    CompetitorAdStaging,
    CompetitorRAGVector,
    CompetitorAggregateRollup,
    CompetitorRefreshConfig,
)
from rag.sampling_engine import select_winning_ads_for_competitor
from rag.tagging_engine import tag_ad_structural_fields
from rag.embeddings import generate_structural_embedding
from rag.diffing_engine import diff_scraped_ads_against_db, compute_next_refresh_schedule
from rag.rag_service import compute_and_save_aggregate_rollups
from services.video_processor import VideoProcessor
from services.intelligence_service import IntelligenceService

logger = logging.getLogger("rag_pipeline")



def classify_destination_type(landing_page_url: str, cta_text: str) -> str:
    url_lower = (landing_page_url or "").lower()
    cta_lower = (cta_text or "").lower()
    if "whatsapp" in url_lower or "wa.me" in url_lower or "whatsapp" in cta_lower:
        return "WhatsApp"
    elif "play.google.com" in url_lower or "apps.apple.com" in url_lower or "install" in cta_lower or "app" in cta_lower:
        return "App"
    elif "instant_form" in url_lower or "lead" in cta_lower or "form" in url_lower:
        return "Instant Form"
    return "Website"


async def run_competitor_rag_pipeline(
    competitor_name: str,
    niche: str = "General",
    country_code: str = "ALL",
    max_ads: int = 30,
    priority_level: str = "standard",
    force_retag: bool = False,
    db: Optional[AsyncSession] = None,
) -> Dict[str, Any]:
    """
    Runs the complete 9-step RAG pipeline for a given competitor.
    """
    logger.info(f"[RAG_PIPELINE] 🚀 Starting RAG pipeline for competitor: '{competitor_name}' (niche: '{niche}', force_retag={force_retag})")

    # 1. Scrape Playwright Meta Ads Library using dedicated Proactor event loop thread (fixes Windows subprocess error)
    scraper = MetaAdsScraper()

    def _run_scraper_in_proactor_thread():
        import sys
        import asyncio
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(
                scraper.run(
                    competitor_name=competitor_name,
                    country_code=country_code,
                    max_ads=max_ads,
                    bypass_cache=force_retag,
                )
            )
        finally:
            loop.close()

    scrape_res = await asyncio.to_thread(_run_scraper_in_proactor_thread)

    scraped_items = scrape_res.get("ads", [])

    close_session_at_end = False
    if db is None:
        session = AsyncSessionLocal()
        close_session_at_end = True
    else:
        session = db

    try:
        # Check if existing staging records exist in DB (with 3-attempt retry for transient DNS/connection blips)
        stmt = select(CompetitorAdStaging).where(
            CompetitorAdStaging.competitor_id.ilike(competitor_name)
        )
        res = None
        for attempt in range(3):
            try:
                res = await session.execute(stmt)
                break
            except Exception as db_err:
                if attempt == 2:
                    raise db_err
                logger.warning(f"[RAG_PIPELINE] DB query transient error (attempt {attempt+1}/3) for '{competitor_name}': {db_err}. Retrying in 1.5s...")
                await asyncio.sleep(1.5)
        existing_models = res.scalars().all()

        if "error" in scrape_res and not scraped_items:
            if not existing_models:
                logger.error(f"[RAG_PIPELINE] ❌ Scraping failed for '{competitor_name}' and no existing staging records: {scrape_res.get('error')}")
                return {
                    "competitor_name": competitor_name,
                    "status": "error",
                    "error": scrape_res.get("error"),
                    "ads_scraped": 0,
                }
            print(f"⚠️ [RAG_PIPELINE] Live Meta scrape timed out/failed, but found {len(existing_models)} existing staging records in DB. Proceeding with RAG pipeline...", flush=True)
            logger.warning(f"⚠️ [RAG_PIPELINE] Live Meta scrape timed out/failed, but found {len(existing_models)} existing staging records in DB. Proceeding with RAG pipeline...")

        existing_dicts = [
            {
                "ad_id": m.ad_id,
                "first_seen": m.first_seen,
                "last_seen": m.last_seen,
                "days_active": m.days_active,
                "is_active": m.is_active,
            }
            for m in existing_models
        ]

        # Normalize scraped items into standard dicts
        normalized_scraped = []
        dummy_indices = {str(n) for n in range(1, 100)}
        for idx, item in enumerate(scraped_items):
            lib_id = item.get("library_id")
            scraped_ad_id = item.get("ad_id") or item.get("id")
            if lib_id:
                ad_id = str(lib_id)
            elif scraped_ad_id and str(scraped_ad_id) not in dummy_indices:
                ad_id = str(scraped_ad_id)
            else:
                copy_str = str(item.get("ad_copy") or item.get("copy") or "")
                url_str = str(item.get("permanent_url") or item.get("ad_creative_url") or "")
                c_hash = hashlib.md5(f"{competitor_name}_{copy_str}_{url_str}".encode("utf-8")).hexdigest()[:10]
                slug = re.sub(r'[\W_]+', '', competitor_name.lower())
                ad_id = f"{slug}_{idx+1}_{c_hash}"

            run_days = int(item.get("run_days") or item.get("days_running") or 1)
            raw_url = item.get("landing_page") or ""
            cta = item.get("cta_text") or "Learn More"
            dest_type = classify_destination_type(raw_url, cta)

            # Prioritize direct video URL if media format is video
            ad_creative_urls = item.get("ad_creative_urls") or []
            video_url = None
            for u in ([item.get("ad_creative_url")] + ad_creative_urls):
                if u and any(ext in str(u).lower() for ext in [".mp4", ".webm", "/video/", "video.f"]):
                    video_url = u
                    break

            creative_ref = video_url or item.get("thumbnail_url") or item.get("permanent_url") or item.get("ad_creative_url") or ""

            normalized_scraped.append({
                "ad_id": ad_id,
                "competitor_id": competitor_name,
                "niche": niche,
                "creative_asset_reference": creative_ref,
                "extracted_frames": item.get("extracted_frames") or [],
                "transcript_text": item.get("transcript_text"),
                "ad_copy_text": item.get("ad_copy") or item.get("copy") or "",
                "cta_type": cta,
                "format": item.get("media_type") or "image",
                "placement": "Feed",
                "destination_type": dest_type,
                "days_active": run_days,
            })


        # Step 1 & Section 9: Diffing Engine
        is_fallback_mode = bool(("error" in scrape_res or not scraped_items) and existing_models)
        if is_fallback_mode:
            print(f"ℹ️ [RAG_PIPELINE] Scrape fallback mode active for '{competitor_name}': preserving {len(existing_dicts)} existing staging ads as active.", flush=True)
            logger.info(f"[RAG_PIPELINE] Scrape fallback mode active for '{competitor_name}': preserving {len(existing_dicts)} existing staging ads as active.")
            new_ads = []
            still_active = existing_dicts
            vanished_ads = []
        else:
            diff_results = diff_scraped_ads_against_db(normalized_scraped, existing_dicts)
            new_ads = diff_results["new_ads"]
            still_active = diff_results["still_active_ads"]
            vanished_ads = diff_results["vanished_ads"]

        # Insert new ads into staging table (safely upserting if ad_id exists globally)
        new_staging_objects = []
        for item in new_ads:
            existing_stg_stmt = select(CompetitorAdStaging).where(CompetitorAdStaging.ad_id == item["ad_id"])
            existing_stg_res = await session.execute(existing_stg_stmt)
            existing_stg = existing_stg_res.scalar_one_or_none()

            if existing_stg:
                existing_stg.competitor_id = competitor_name
                existing_stg.niche = niche
                existing_stg.creative_asset_reference = item["creative_asset_reference"]
                if item.get("extracted_frames") and not existing_stg.extracted_frames:
                    existing_stg.extracted_frames = item.get("extracted_frames")
                if item.get("transcript_text") and not existing_stg.transcript_text:
                    existing_stg.transcript_text = item.get("transcript_text")
                existing_stg.ad_copy_text = item["ad_copy_text"]
                existing_stg.cta_type = item["cta_type"]
                existing_stg.format = item["format"]
                existing_stg.placement = item["placement"]
                existing_stg.destination_type = item["destination_type"]
                existing_stg.days_active = item["days_active"]
                existing_stg.last_seen = datetime.utcnow()
                existing_stg.is_active = True
                new_staging_objects.append(existing_stg)
            else:
                stg = CompetitorAdStaging(
                    ad_id=item["ad_id"],
                    competitor_id=competitor_name,
                    niche=niche,
                    creative_asset_reference=item["creative_asset_reference"],
                    extracted_frames=item.get("extracted_frames"),
                    transcript_text=item.get("transcript_text"),
                    ad_copy_text=item["ad_copy_text"],
                    cta_type=item["cta_type"],
                    format=item["format"],
                    placement=item["placement"],
                    destination_type=item["destination_type"],
                    days_active=item["days_active"],
                    first_seen=datetime.utcnow(),
                    last_seen=datetime.utcnow(),
                    is_active=True,
                )
                session.add(stg)
                new_staging_objects.append(stg)
        await session.commit()

        # Update vanished ads
        for item in vanished_ads:
            v_stmt = select(CompetitorAdStaging).where(CompetitorAdStaging.ad_id == item["ad_id"])
            v_res = await session.execute(v_stmt)
            v_obj = v_res.scalar_one_or_none()
            if v_obj:
                v_obj.is_active = False

        # Update still-active ads (mark active, update last_seen and fresh metadata)
        fresh_map = {item["ad_id"]: item for item in normalized_scraped}
        for item in still_active:
            s_stmt = select(CompetitorAdStaging).where(CompetitorAdStaging.ad_id == item["ad_id"])
            s_res = await session.execute(s_stmt)
            s_obj = s_res.scalar_one_or_none()
            if s_obj:
                fresh = fresh_map.get(item["ad_id"], {})
                s_obj.is_active = True
                s_obj.last_seen = datetime.utcnow()
                if fresh.get("creative_asset_reference"):
                    s_obj.creative_asset_reference = fresh["creative_asset_reference"]
                if fresh.get("format"):
                    s_obj.format = fresh["format"]
                if fresh.get("extracted_frames"):
                    if len(fresh.get("extracted_frames") or []) >= 5 or not s_obj.extracted_frames:
                        s_obj.extracted_frames = fresh["extracted_frames"]
                if fresh.get("transcript_text") and not s_obj.transcript_text:
                    s_obj.transcript_text = fresh["transcript_text"]
                if fresh.get("days_active"):
                    s_obj.days_active = fresh["days_active"]
        await session.commit()

        # Fetch full list of active ads for relative percentile sampling
        all_active_stmt = select(CompetitorAdStaging).where(
            CompetitorAdStaging.competitor_id.ilike(competitor_name),
            CompetitorAdStaging.is_active == True
        )
        active_res = await session.execute(all_active_stmt)
        active_staging = active_res.scalars().all()

        active_dicts = [
            {
                "ad_id": m.ad_id,
                "ad_copy_text": m.ad_copy_text,
                "cta_type": m.cta_type,
                "format": m.format,
                "destination_type": m.destination_type,
                "creative_asset_reference": m.creative_asset_reference,
                "extracted_frames": m.extracted_frames,
                "transcript_text": m.transcript_text,
                "days_active": m.days_active or 1,
            }
            for m in active_staging
        ]

        # Step 2: Relative Percentile & Longevity Computation
        winning_candidates, processed_all = select_winning_ads_for_competitor(active_dicts)
        print(f"📊 [RAG_PIPELINE] Relative sampling selected {len(winning_candidates)} winning ads out of {len(processed_all)} active ads.", flush=True)
        logger.info(f"[RAG_PIPELINE] Relative sampling selected {len(winning_candidates)} winning ads out of {len(processed_all)} active ads.")

        # Step 3, 4, 5: Tagging, Structural Summary & Embedding Indexing
        ad_ids = [ad["ad_id"] for ad in winning_candidates]
        existing_vecs = {}
        if ad_ids:
            vec_stmt = select(CompetitorRAGVector).where(CompetitorRAGVector.ad_id.in_(ad_ids))
            vec_res = await session.execute(vec_stmt)
            existing_vecs = {v.ad_id: v for v in vec_res.scalars().all()}

        ads_to_tag = []
        tagged_and_indexed = 0

        for ad_item in winning_candidates:
            existing_vec = existing_vecs.get(ad_item["ad_id"])
            if existing_vec and not force_retag:
                existing_vec.longevity_tier = ad_item["longevity_tier"]
                existing_vec.is_active = True
                print(f"⏩ [RAG_PIPELINE] Ad '{ad_item['ad_id']}' already indexed in DB. Skipping Vision AI (pass force_retag=true to re-tag).", flush=True)
                logger.info(f"⏩ [RAG_PIPELINE] Ad '{ad_item['ad_id']}' already indexed in DB. Skipping Vision AI (pass force_retag=true to re-tag).")
            else:
                ads_to_tag.append(ad_item)

        await session.commit()

        async def process_ad_ai_assets(ad_item):
            # Extract 5 timeline keyframes for winning video ads if missing or only containing static card screenshots (< 5 frames)
            is_video_ad = (
                ad_item.get("format") == "video" or
                any(ext in str(ad_item.get("creative_asset_reference") or "").lower() for ext in [".mp4", ".webm", "/video/", "video.f"])
            )

            new_extracted_frames = None
            media_url = None

            if is_video_ad and len(ad_item.get("extracted_frames") or []) < 5:
                media_url = ad_item.get("creative_asset_reference") or ""
                if not (media_url and any(ext in media_url.lower() for ext in [".mp4", ".webm", "/video/", "video.f"])):
                    # Search ad_creative_urls for video URL
                    for u in (ad_item.get("ad_creative_urls") or []):
                        if u and any(ext in str(u).lower() for ext in [".mp4", ".webm", "/video/", "video.f"]):
                            media_url = u
                            break

                if media_url and any(ext in media_url.lower() for ext in [".mp4", ".webm", "/video/", "video.f"]):
                    print(f"🎬 [VIDEO_PROCESSOR] Slicing 5 timeline keyframes (0%, 25%, 50%, 75%, 100%) for winning video ad '{ad_item['ad_id']}'...", flush=True)
                    logger.info(f"[VIDEO_PROCESSOR] Slicing 5 timeline keyframes for winning video ad '{ad_item['ad_id']}'...")
                    video_frames = await VideoProcessor.extract_frames_as_base64(media_url, num_frames=5)
                    if video_frames:
                        ad_item["extracted_frames"] = video_frames
                        ad_item["format"] = "video"
                        new_extracted_frames = video_frames

            print(f"🎨 [VISION_AI] Processing ad '{ad_item['ad_id']}' (force_retag={force_retag})...", flush=True)

            tags, structural_summary = await tag_ad_structural_fields(
                ad_copy=ad_item["ad_copy_text"],
                cta_text=ad_item["cta_type"],
                format_type=ad_item["format"],
                destination_type=ad_item["destination_type"],
                longevity_tier=ad_item["longevity_tier"],
                media_url=ad_item["creative_asset_reference"],
                extracted_frames=ad_item.get("extracted_frames"),
                transcript_text=ad_item.get("transcript_text"),
            )

            embedding_vec = generate_structural_embedding(structural_summary)

            return {
                "ad_item": ad_item,
                "tags": tags,
                "structural_summary": structural_summary,
                "embedding_vec": embedding_vec,
                "new_extracted_frames": new_extracted_frames,
                "media_url": media_url,
            }

        if ads_to_tag:
            ai_results = await asyncio.gather(*[process_ad_ai_assets(ad) for ad in ads_to_tag])

            for res_item in ai_results:
                ad_item = res_item["ad_item"]
                tags = res_item["tags"]
                structural_summary = res_item["structural_summary"]
                embedding_vec = res_item["embedding_vec"]
                new_extracted_frames = res_item["new_extracted_frames"]
                media_url = res_item["media_url"]

                if new_extracted_frames:
                    stg_stmt = select(CompetitorAdStaging).where(CompetitorAdStaging.ad_id == ad_item["ad_id"])
                    stg_res = await session.execute(stg_stmt)
                    stg_obj = stg_res.scalar_one_or_none()
                    if stg_obj:
                        stg_obj.extracted_frames = new_extracted_frames
                        stg_obj.format = "video"
                        if media_url and stg_obj.creative_asset_reference != media_url:
                            stg_obj.creative_asset_reference = media_url
                        # Flush this large blob immediately in its own round-trip to avoid
                        # SSL "bad length / EOF" errors from Supabase when batching multiple
                        # large base64 payloads together via executemany.
                        try:
                            await session.flush()
                        except Exception as flush_err:
                            logger.warning(f"[RAG_PIPELINE] Frame flush warning for ad '{ad_item['ad_id']}': {flush_err}")

                existing_vec = existing_vecs.get(ad_item["ad_id"])
                if existing_vec:
                    existing_vec.hook_type = tags["hook_type"]
                    existing_vec.emotional_angle = tags["emotional_angle"]
                    existing_vec.offer_structure = tags["offer_structure"]
                    existing_vec.visual_style = tags["visual_style"]
                    existing_vec.pacing_structure = tags.get("pacing_structure", "static_hold")
                    existing_vec.copy_tone = tags.get("copy_tone", "casual")
                    existing_vec.funnel_stage_inference = tags["funnel_stage_inference"]
                    existing_vec.longevity_tier = ad_item["longevity_tier"]
                    existing_vec.structural_summary_text = structural_summary
                    existing_vec.embedding = embedding_vec
                    existing_vec.is_active = True
                else:
                    rag_vec = CompetitorRAGVector(
                        ad_id=ad_item["ad_id"],
                        competitor_id=competitor_name,
                        niche=niche,
                        hook_type=tags["hook_type"],
                        emotional_angle=tags["emotional_angle"],
                        offer_structure=tags["offer_structure"],
                        visual_style=tags["visual_style"],
                        pacing_structure=tags.get("pacing_structure", "static_hold"),
                        copy_tone=tags.get("copy_tone", "casual"),
                        funnel_stage_inference=tags["funnel_stage_inference"],
                        destination_type=ad_item["destination_type"],
                        longevity_tier=ad_item["longevity_tier"],
                        structural_summary_text=structural_summary,
                        embedding=embedding_vec,
                        is_active=True,
                    )
                    session.add(rag_vec)

                tagged_and_indexed += 1

            await session.commit()

        # Step 6: Time-Series Aggregate Rollup Computations
        rollups = await compute_and_save_aggregate_rollups(session, competitor_name, niche)

        # ── Intelligence Layer ──
        # Compute advertiser scale, creative reuse, signal scoring,
        # and the idempotent brand-level intelligence summary.
        brand_summary: Optional[Dict[str, Any]] = None
        try:
            intel_scale = await IntelligenceService.compute_advertiser_scale(session, competitor_name)
            print(f"📊 [INTELLIGENCE] Advertiser scale for '{competitor_name}': {intel_scale['active_ad_count']} active ads, {intel_scale['unique_creatives']} unique creatives", flush=True)

            intel_reuse = await IntelligenceService.compute_creative_reuse(session, competitor_name)
            print(f"🎨 [INTELLIGENCE] Creative reuse computed: {len(intel_reuse)} unique creatives identified", flush=True)

            await IntelligenceService.score_all_ads(session, competitor_name)
            print(f"📈 [INTELLIGENCE] Signal scores computed for all active ads of '{competitor_name}'", flush=True)

            # Brand-level intelligence summary (idempotent upsert into brand_intelligence)
            brand_summary = await IntelligenceService.refresh_brand_summary(
                session, competitor_name, niche=niche
            )
            print(
                f"🧾 [INTELLIGENCE] Brand summary refreshed for '{competitor_name}': "
                f"{brand_summary['active_ads']} active ads, "
                f"est. total spend {brand_summary['estimated_total_spend']}, "
                f"top ad score {brand_summary['max_high_signal_score']}",
                flush=True,
            )

            await session.commit()
        except Exception as intel_err:
            print(f"⚠️ [INTELLIGENCE] Intelligence computation failed for '{competitor_name}': {intel_err}", flush=True)
            logger.warning(f"[INTELLIGENCE] Intelligence computation failed for '{competitor_name}': {intel_err}")
            brand_summary = None

        # Section 9: Refresh Schedule Calculation
        interval_days, next_refresh = compute_next_refresh_schedule(priority_level, niche)

        cfg_stmt = select(CompetitorRefreshConfig).where(CompetitorRefreshConfig.competitor_id == competitor_name)
        cfg_res = await session.execute(cfg_stmt)
        cfg_obj = cfg_res.scalar_one_or_none()

        if not cfg_obj:
            cfg_obj = CompetitorRefreshConfig(
                competitor_id=competitor_name,
                priority_level=priority_level,
                niche_type=niche,
                refresh_interval_days=interval_days,
                last_refreshed_at=datetime.utcnow(),
                next_scheduled_refresh=next_refresh,
            )
            session.add(cfg_obj)
        else:
            cfg_obj.last_refreshed_at = datetime.utcnow()
            cfg_obj.next_scheduled_refresh = next_refresh
            cfg_obj.refresh_interval_days = interval_days

        await session.commit()

        logger.info(f"[RAG_PIPELINE] ✅ RAG Pipeline completed for '{competitor_name}'. Next refresh: {next_refresh.isoformat()}")

        return {
            "competitor_name": competitor_name,
            "status": "success",
            "total_scraped": len(scraped_items),
            "new_ads_staged": len(new_ads),
            "winning_ads_indexed": tagged_and_indexed,
            "total_winning_candidates": len(winning_candidates),
            "aggregate_rollups": rollups,
            "brand_summary": {
                "brand": brand_summary["brand"],
                "total_collected_ads": brand_summary["total_collected_ads"],
                "active_ads": brand_summary["active_ads"],
                "inactive_ads": brand_summary["inactive_ads"],
                "estimated_total_spend": brand_summary["estimated_total_spend"],
                "top_ads_count": brand_summary["top_ads_count"],
            } if brand_summary else None,
            "next_scheduled_refresh": next_refresh.isoformat(),
        }

    finally:
        if close_session_at_end:
            await session.close()
