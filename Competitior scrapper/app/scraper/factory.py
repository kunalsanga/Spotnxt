from app.interfaces.i_scraper import IScraper
from app.config import settings

class ScraperFactory:
    @staticmethod
    def create(scraper_type: str = None) -> IScraper:
        """
        Creates and returns an IScraper instance based on the configuration.
        """
        if scraper_type is None:
            scraper_type = settings.SCRAPER_TYPE

        if scraper_type.lower() == "playwright":
            from app.scraper.meta_scraper import MetaAdsScraper
            return MetaAdsScraper()
        elif scraper_type.lower() == "pinchtab":
            from app.scraper.pinchtab_scraper import PinchTabScraper
            return PinchTabScraper()
        else:
            raise ValueError(f"Unknown scraper type: {scraper_type}")
