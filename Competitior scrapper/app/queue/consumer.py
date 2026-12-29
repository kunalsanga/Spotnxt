import json
import logging
import asyncio
from typing import Optional, Tuple
from app.schemas.job import Job
from app.queue.redis_client import get_redis_client
from app.config import settings
from redis.exceptions import ResponseError

logger = logging.getLogger("scraper.consumer")

class JobConsumer:
    def __init__(self, consumer_name: str):
        self.redis = get_redis_client()
        self.stream_name = settings.QUEUE_NAME
        self.group_name = settings.CONSUMER_GROUP
        self.consumer_name = consumer_name

    async def initialize_group(self):
        try:
            # Create the stream and consumer group, starting from '0'
            await self.redis.xgroup_create(self.stream_name, self.group_name, id='0', mkstream=True)
            logger.info(f"Consumer group {self.group_name} created on stream {self.stream_name}")
        except ResponseError as e:
            if "BUSYGROUP Consumer Group name already exists" in str(e):
                pass # Group already exists
            else:
                raise e

    async def fetch_job(self, block_ms: int = 2000) -> Optional[Tuple[str, Job]]:
        """Wait for a job and return (message_id, Job)"""
        try:
            # Read from the stream using consumer group
            # '>' means read new messages not delivered to any other consumer
            streams = await self.redis.xreadgroup(
                groupname=self.group_name,
                consumername=self.consumer_name,
                streams={self.stream_name: ">"},
                count=1,
                block=block_ms
            )
            
            if streams:
                # streams format: [[stream_name, [(message_id, {field: value})]]]
                stream_name, messages = streams[0]
                message_id, data = messages[0]
                
                payload = data.get("payload")
                if payload:
                    job = Job.model_validate_json(payload)
                    return message_id, job
        except Exception as e:
            logger.error(f"Error fetching job: {e}")
            
        return None

    async def ack_job(self, message_id: str):
        """Acknowledge message processing"""
        await self.redis.xack(self.stream_name, self.group_name, message_id)
        logger.info(f"Acknowledged message {message_id}")
