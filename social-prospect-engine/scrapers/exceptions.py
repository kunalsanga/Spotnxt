class ScraperError(Exception):
    """Base exception for all scraper errors."""
    pass

class ScraperRateLimitError(ScraperError):
    """Raised when the underlying provider hits a rate limit."""
    pass

class ScraperAuthError(ScraperError):
    """Raised when there is an authentication error with the provider."""
    pass
