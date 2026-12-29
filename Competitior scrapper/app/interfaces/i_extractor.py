from abc import ABC, abstractmethod
from typing import List, Any

class IExtractor(ABC):
    @abstractmethod
    def extract(self, html: str) -> List[Any]:
        """Extracts structured data from HTML."""
        pass
