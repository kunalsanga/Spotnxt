import logging
import time
import re
import uuid
from typing import Tuple
from app.schemas.job import Job, JobStatus
from app.interfaces.i_scraper import IScraper
from app.extractor.meta_extractor import MetaExtractor
from app.interfaces.i_storage import IStorage
from app.validator.ad_validator import AdValidator
from app.storage.asset_manager import AssetManager

logger = logging.getLogger("scraper.pipeline")

class ScrapingPipeline:
    def __init__(
        self,
        scraper: IScraper,
        extractor: MetaExtractor,
        validator: AdValidator,
        storage: IStorage,
        worker_id: str
    ):
        self.scraper = scraper
        self.extractor = extractor
        self.validator = validator
        self.storage = storage
        self.worker_id = worker_id

    async def process_job(self, job: Job) -> Tuple[bool, dict]:
        start_time = time.time()
        queue_wait_time = start_time - job.created_at.timestamp()
        
        logger.info(f"[{self.worker_id}] Starting pipeline for job {job.job_id} (brand: {job.brand})")
        await self.storage.update_job_status(job.job_id, JobStatus.RUNNING)
        
        metrics = {
            "found": 0,
            "failed": 0,
            "skipped": 0,
            "retry_count": 0,
            "time_per_ad": 0.0
        }
        
        asset_manager = AssetManager(job.brand)
        total_ads_processed = 0
        ad_processing_start = time.time()

        try:
            async for html, locator in self.scraper.stream_ads(job.brand):
                total_ads_processed += 1
                ad_start_time = time.time()
                
                # Quick extract ad_id for folder structure
                match = re.search(r"Library ID:\s*(\d+)", html)
                ad_id = match.group(1) if match else f"unknown_{uuid.uuid4().hex[:8]}"
                
                # 1. Take Screenshot first to capture state
                screenshot_path = await asset_manager.save_screenshot(locator, ad_id)
                
                # 2. Extract Metadata
                raw_ads = self.extractor.extract(html, job.brand)
                
                # 3. Save HTML if validation fails (optional debugging)
                valid_ads = self.validator.validate(raw_ads)
                if not valid_ads:
                    metrics["failed"] += 1
                    asset_manager.save_html(html, ad_id)
                    logger.warning(f"Validation failed for ad {ad_id}, HTML saved for debugging.")
                    continue
                    
                ad = valid_ads[0]
                ad.job_id = job.job_id
                ad.worker_id = self.worker_id
                ad.screenshot_path = screenshot_path
                
                # Optional debug mode saving of HTML
                # asset_manager.save_html(html, ad_id) 
                
                # 4. Download Media
                img_paths = await asset_manager.download_media(ad.image_urls, ad_id, "image")
                vid_paths = await asset_manager.download_media(ad.video_urls, ad_id, "video")
                
                ad.image_urls = img_paths
                ad.video_urls = vid_paths
                local_media_paths = img_paths + vid_paths
                
                # 5. Extract/Generate Creative Hash
                ad.creative_hash = self.extractor.generate_creative_hash(ad, local_media_paths)
                
                # 6. Duplicate Check (Check PostgreSQL)
                is_duplicate = await self.storage.ad_exists(
                    meta_ad_id=ad.meta_ad_id,
                    landing_url=ad.landing_url,
                    creative_hash=ad.creative_hash
                )
                
                if is_duplicate:
                    metrics["skipped"] += 1
                    logger.info(f"Skipped duplicate ad {ad_id}")
                    continue
                
                # 7. Save JSON and Raw Manifest
                ad.json_path = asset_manager.save_json(ad.model_dump(), ad_id)
                asset_manager.save_raw_manifest(ad, html)
                
                # 8. Store Metadata into PostgreSQL
                await self.storage.save_metadata(ad)
                metrics["found"] += 1
                
                # Metrics
                ad_end_time = time.time()
                metrics["time_per_ad"] = ((metrics["time_per_ad"] * (total_ads_processed - 1)) + (ad_end_time - ad_start_time)) / total_ads_processed

            # Pipeline completed
            await self.storage.update_job_status(job.job_id, JobStatus.COMPLETED)
            
            runtime = time.time() - start_time
            logger.info(f"=== Job {job.job_id} Completed ===")
            logger.info(f"Ads Saved: {metrics['found']}")
            logger.info(f"Ads Failed: {metrics['failed']}")
            logger.info(f"Skipped Duplicates: {metrics['skipped']}")
            logger.info(f"Average Time/Ad: {metrics['time_per_ad']:.2f}s")
            logger.info(f"Queue Wait Time: {queue_wait_time:.2f}s")
            logger.info(f"Total Worker Runtime: {runtime:.2f}s")
            
            metrics["total_runtime"] = runtime
            return True, metrics

        except Exception as e:
            logger.error(f"Pipeline failed for job {job.job_id}: {e}")
            await self.storage.update_job_status(job.job_id, JobStatus.FAILED)
            return False, metrics
        finally:
            await self.scraper.close()
