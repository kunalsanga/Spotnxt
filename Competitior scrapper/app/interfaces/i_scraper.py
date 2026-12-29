from abc import ABC, abstractmethod
from typing import AsyncGenerator, Tuple, Any

class IScraper(ABC):
    @abstractmethod
    async def initialize(self) -> None:
        """Initialize the scraper backend."""
        pass
        
    @abstractmethod
    async def open_meta_ads(self) -> None:
        """Open the Meta Ads Library page."""
        pass

    @abstractmethod
    async def search_brand(self, target: str) -> None:
        """Search for the competitor brand."""
        pass

    @abstractmethod
    async def scroll_ads(self) -> None:
        """Scroll the page to load advertisements."""
        pass

    @abstractmethod
    async def stream_ads(self, target: str) -> AsyncGenerator[Tuple[str, Any], None]:
        """Orchestrate the flow and yield (html, locator) for each ad."""
        yield "", None
        
    @abstractmethod
    async def screenshot(self, locator: Any, path: str) -> None:
        """Capture a screenshot of an element."""
        pass

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources."""
        pass
