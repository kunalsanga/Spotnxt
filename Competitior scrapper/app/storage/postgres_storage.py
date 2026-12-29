import logging
from typing import Optional, Any
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy import select, or_
from app.interfaces.i_storage import IStorage
from app.models.ads import AdModel
from app.models.jobs import JobModel
from app.models.base import Base
from app.config import settings

logger = logging.getLogger("scraper.storage.postgres")

class PostgresStorage(IStorage):
    def __init__(self):
        self.engine = create_async_engine(settings.DATABASE_URL, echo=False)
        self.async_session = sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )

    async def initialize(self):
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            logger.info("Database tables initialized.")

    async def save_metadata(self, ad: Any) -> None:
        if not ad:
            return
            
        async with self.async_session() as session:
            stmt = insert(AdModel).values(
                meta_ad_id=ad.meta_ad_id,
                brand=ad.brand,
                status=ad.status,
                headline=ad.headline,
                primary_text=ad.primary_text,
                description=ad.description,
                cta=ad.cta,
                landing_url=ad.landing_url,
                platforms=ad.platforms,
                start_date=ad.start_date,
                image_urls=ad.image_urls,
                video_urls=ad.video_urls,
                creative_hash=ad.creative_hash,
                scraped_at=ad.scraped_at,
                worker_id=ad.worker_id,
                job_id=ad.job_id,
                screenshot_path=ad.screenshot_path,
                html_path=ad.html_path,
                json_path=ad.json_path
            )
            
            # On conflict, update mutable fields
            stmt = stmt.on_conflict_do_update(
                index_elements=['meta_ad_id'],
                set_=dict(
                    status=stmt.excluded.status,
                    scraped_at=stmt.excluded.scraped_at,
                    worker_id=stmt.excluded.worker_id,
                    job_id=stmt.excluded.job_id
                )
            )
            
            await session.execute(stmt)
            await session.commit()

    async def ad_exists(self, meta_ad_id: str, landing_url: Optional[str] = None, creative_hash: Optional[str] = None) -> bool:
        async with self.async_session() as session:
            conditions = [AdModel.meta_ad_id == meta_ad_id]
            
            if landing_url:
                conditions.append(AdModel.landing_url == landing_url)
            if creative_hash:
                conditions.append(AdModel.creative_hash == creative_hash)
                
            query = select(AdModel.id).where(or_(*conditions)).limit(1)
            result = await session.execute(query)
            return result.scalar() is not None

    async def update_job_status(self, job_id: str, status: str) -> None:
        async with self.async_session() as session:
            # Upsert logic for job tracking
            stmt = insert(JobModel).values(
                job_id=job_id,
                status=status
            ).on_conflict_do_update(
                index_elements=['job_id'],
                set_=dict(status=status)
            )
            await session.execute(stmt)
            await session.commit()
