#!/bin/bash
# scripts/start_video_ads_worker.sh
#
# Starts the Celery worker for the video-ads pipeline.
# Run this on a GPU-enabled machine or separate worker container.
#
# Usage:
#   chmod +x scripts/start_video_ads_worker.sh
#   ./scripts/start_video_ads_worker.sh

set -e

# Number of concurrent worker processes (set to 1 on GPU to avoid VRAM contention)
CONCURRENCY=${CELERY_CONCURRENCY:-2}
LOG_LEVEL=${CELERY_LOG_LEVEL:-info}

echo "🎬 Starting Spotnxt Video Ads Celery Worker"
echo "   Queue      : video_ads"
echo "   Concurrency: $CONCURRENCY"
echo "   Log level  : $LOG_LEVEL"
echo ""

celery -A services.video_ads.celery_app worker \
    --loglevel="$LOG_LEVEL" \
    --queues=video_ads \
    --concurrency="$CONCURRENCY" \
    --hostname=video-ads-worker@%h \
    --max-tasks-per-child=10
