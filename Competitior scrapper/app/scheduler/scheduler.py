import asyncio
import logging
from app.queue.producer import JobProducer

logger = logging.getLogger("scraper.scheduler")

class Scheduler:
    def __init__(self):
        self.producer = JobProducer()
        
    async def run(self):
        logger.info("Scheduler starting...")
        
        # For Phase 1 prototype, we push dummy jobs and exit
        brands = ["Nike", "Adidas", "Apple", "Samsung", "Puma"]
        
        logger.info(f"Scheduling {len(brands)} brands for scraping...")
        jobs = await self.producer.push_jobs(brands)
        
        logger.info("Initial scheduling complete.")
        return jobs
