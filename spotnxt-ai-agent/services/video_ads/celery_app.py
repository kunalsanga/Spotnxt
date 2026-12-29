"""services/video_ads/celery_app.py

Celery application for the video-ads pipeline.

Supports two broker backends controlled by the CELERY_BROKER env var:

  Local development (default):
      CELERY_BROKER=redis        → uses Redis at REDIS_URL
      Start worker:  celery -A services.video_ads.celery_app worker --loglevel=info -Q video_ads --pool=solo

  Production (Azure → AWS SQS):
      CELERY_BROKER=sqs          → uses AWS SQS via boto3
      Start worker:  celery -A services.video_ads.celery_app worker --loglevel=info -Q video_ads --pool=solo --max-tasks-per-child=10
"""

import os
from celery import Celery
from dotenv import load_dotenv

load_dotenv()

# ── Broker Selection ─────────────────────────────────────────────────────────
# Set CELERY_BROKER=sqs in production .env to use AWS SQS
# Set CELERY_BROKER=redis (or leave unset) for local development
BROKER_TYPE = os.getenv("CELERY_BROKER", "redis").lower()

if BROKER_TYPE == "sqs":
    # ── AWS SQS Broker ───────────────────────────────────────────────────
    # SQS transport uses boto3 under the hood, which automatically reads:
    #   AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_DEFAULT_REGION
    # from environment variables (or IAM role if on EC2/ECS).
    broker_url = "sqs://"
    AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "ap-south-1")

    celery_app = Celery("video_ads", broker=broker_url)

    celery_app.conf.update(
        # SQS-specific transport options
        broker_transport_options={
            "region": AWS_REGION,
            # SQS visibility timeout — how long a message is "locked" while
            # a worker processes it. Must be longer than the longest task.
            # Video rendering can take up to 10 minutes.
            "visibility_timeout": 900,    # 15 minutes
            "polling_interval": 5,        # check for new tasks every 5 seconds
            "wait_time_seconds": 20,      # SQS long-polling (reduces API calls & cost)
            "queue_name_prefix": "spotnxt-",  # queues become spotnxt-video_ads
        },
        # SQS does NOT support result backends.
        # We track all status via our PostgreSQL VideoAdJob table instead.
        task_ignore_result=True,
    )

else:
    # ── Redis Broker (Local Development) ─────────────────────────────────
    try:
        from agents.config import agent_config
        redis_url = agent_config.REDIS_URL if agent_config else "redis://localhost:6379/0"
    except Exception:
        redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    celery_app = Celery("video_ads", broker=redis_url, backend=redis_url)


# ── Auto-discover tasks ──────────────────────────────────────────────────────
# This tells Celery to import the tasks module so it registers all @app.task functions
celery_app.conf.include = ["services.video_ads.tasks"]

# ── Common Configuration (applies to both brokers) ──────────────────────────
celery_app.conf.update(
    task_queues={
        "video_ads": {"exchange": "video_ads", "routing_key": "video_ads"},
    },
    task_default_queue="video_ads",
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,

    # Reliability settings
    task_acks_late=True,              # ACK only after task completes (not when received)
    task_reject_on_worker_lost=True,  # Re-queue if worker crashes mid-task
    task_max_retries=3,
    broker_connection_retry_on_startup=True,

    # Memory management — restart worker process after N tasks to prevent leaks
    # (critical for video rendering which loads large MP4 files into RAM)
    worker_max_tasks_per_child=10,

    # Time limits for video generation tasks
    task_time_limit=900,        # hard kill after 15 minutes
    task_soft_time_limit=840,   # raise SoftTimeLimitExceeded after 14 minutes
)
