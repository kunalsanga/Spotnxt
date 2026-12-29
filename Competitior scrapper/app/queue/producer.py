import json
import logging
from typing import List
from app.schemas.job import Job
from app.queue.redis_client import get_redis_client
from app.config import settings

logger = logging.getLogger("scraper.producer")

class JobProducer:
    def __init__(self):
        self.redis = get_redis_client()
        self.stream_name = settings.QUEUE_NAME

    async def push_job(self, brand: str) -> Job:
        job = Job(brand=brand)
        payload = job.model_dump_json()
        
        # XADD to Redis Stream
        await self.redis.xadd(self.stream_name, {"payload": payload})
        logger.info(f"Pushed job {job.job_id} for brand {brand}")
        return job

    async def push_jobs(self, brands: List[str]) -> List[Job]:
        jobs = []
        for brand in brands:
            job = await self.push_job(brand)
            jobs.append(job)
        return jobs
