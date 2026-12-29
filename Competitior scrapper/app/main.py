import asyncio
import argparse
import logging
import sys

# Ensure app is in path
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import settings

logger = logging.getLogger("scraper.main")

async def run_worker(worker_id: str):
    from app.workers.worker import Worker
    from app.storage.postgres_storage import PostgresStorage
    from app.pipeline.scraping_pipeline import ScrapingPipeline
    from app.scraper.factory import ScraperFactory
    from app.extractor.meta_extractor import MetaExtractor
    from app.validator.ad_validator import AdValidator
    import aiohttp
    
    # Initialize DB tables
    storage = PostgresStorage()
    await storage.initialize()
    
    # Health check for PinchTab
    if settings.SCRAPER_TYPE.lower() == "pinchtab":
        try:
            logger.info(f"Performing health check on PinchTab at {settings.PINCHTAB_HOST}:{settings.PINCHTAB_PORT}...")
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{settings.PINCHTAB_HOST}:{settings.PINCHTAB_PORT}", timeout=5) as response:
                    if response.status != 200 and response.status != 404:
                        # 404 is acceptable if hitting root, we just need to know the server is up.
                        logger.warning(f"PinchTab server responded with status {response.status}")
        except Exception as e:
            logger.error(f"PinchTab health check failed. Ensure PinchTab is running. Error: {e}")
            return
            
    # Dependency Injection
    scraper = ScraperFactory.create(settings.SCRAPER_TYPE)
    extractor = MetaExtractor()
    validator = AdValidator()
    
    pipeline = ScrapingPipeline(
        scraper=scraper,
        extractor=extractor,
        validator=validator,
        storage=storage,
        worker_id=worker_id
    )
    
    worker = Worker(worker_id=worker_id, pipeline=pipeline)
    await worker.run()

async def run_scheduler():
    from app.scheduler.scheduler import Scheduler
    from app.storage.postgres_storage import PostgresStorage
    
    # Initialize DB tables
    storage = PostgresStorage()
    await storage.initialize()
    
    scheduler = Scheduler()
    await scheduler.run()

def main():
    parser = argparse.ArgumentParser(description="Distributed Scraper")
    parser.add_argument("mode", choices=["worker", "scheduler"], help="Mode to run")
    parser.add_argument("--id", type=str, help="Worker ID", default="Worker-1")
    
    args = parser.parse_args()
    
    # Set Windows event loop policy
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        
    if args.mode == "worker":
        asyncio.run(run_worker(args.id))
    elif args.mode == "scheduler":
        asyncio.run(run_scheduler())

if __name__ == "__main__":
    main()
