from abc import ABC, abstractmethod
from typing import List, Any, Optional

class IStorage(ABC):
    @abstractmethod
    async def save_metadata(self, ad: Any) -> None:
        pass

    @abstractmethod
    async def ad_exists(self, meta_ad_id: str, landing_url: Optional[str] = None, creative_hash: Optional[str] = None) -> bool:
        pass

    @abstractmethod
    async def update_job_status(self, job_id: str, status: str) -> None:
        pass
