from abc import ABC, abstractmethod
from typing import Optional

class IProxyManager(ABC):
    @abstractmethod
    async def get_proxy(self) -> Optional[str]:
        pass
