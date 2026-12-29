import asyncio
import logging
from app.queue.consumer import JobConsumer
from app.pipeline.scraping_pipeline import ScrapingPipeline

logger = logging.getLogger("scraper.worker")

class Worker:
    def __init__(self, worker_id: str, pipeline: ScrapingPipeline):
        self.worker_id = worker_id
        self.consumer = JobConsumer(consumer_name=worker_id)
        self.pipeline = pipeline

    async def run(self):
        logger.info(f"Worker {self.worker_id} starting...")
        await self.consumer.initialize_group()
        
        while True:
            try:
                result = await self.consumer.fetch_job(block_ms=2000)
                if not result:
                    await asyncio.sleep(0.5)
                    continue
                    
                message_id, job = result
                logger.info(f"[{self.worker_id}] Picked job: {job.job_id} (Brand: {job.brand})")
                
                success, _ = await self.pipeline.process_job(job)
                
                if success:
                    await self.consumer.ack_job(message_id)
                    logger.info(f"[{self.worker_id}] Successfully processed job for {job.brand}")
                else:
                    await self.consumer.mark_failed(message_id, job)
                    logger.error(f"[{self.worker_id}] Failed to process job for {job.brand}")
                    
            except Exception as e:
                logger.error(f"[{self.worker_id}] Unexpected error in worker loop: {e}")
                await asyncio.sleep(1)
