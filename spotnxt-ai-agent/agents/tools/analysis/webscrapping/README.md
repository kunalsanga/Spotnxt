# Web Scraping Module

This module provides a plug-and-play web scraping service using Playwright.

## Usage

```python
from agents.tools.analysis.webscrapping import scrape_website

result = await scrape_website("https://example.com")
print(result["scraped_text"])
```

## API Endpoint

`POST /api/web-scraper/scrape`

**Request Body:**
```json
{
  "url": "https://example.com",
  "wait_for_selector": ".optional-selector",
  "timeout_ms": 30000
}
```

**Response:**
```json
{
  "scraped_text": "...",
  "logs": ["Step 1...", "Step 2..."],
  "success": true
}
```
