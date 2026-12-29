class MetaLocators:
    # We avoid hardcoded classes where possible and prefer semantic markers

    # The main container for an ad card
    # Meta ads often include "Library ID:" text, we find the container based on this
    AD_CARD = "div.x1yztbdb, div._1n-e, div:has(> div > span:has-text('Library ID:'))"

    # Within the ad card, locators for specific fields:
    LIBRARY_ID_TEXT = "span:has-text('Library ID:')"
    
    # Status is usually 'Active' or 'Inactive'
    STATUS_TEXT = "span:has-text('Active'), span:has-text('Inactive')"

    # Dates usually follow "Started running on X"
    START_DATE_TEXT = "span:has-text('Started running on')"

    # Primary text usually has specific semantic structure or classes
    PRIMARY_TEXT = "div[style*='white-space: pre-wrap;']"
    
    # The CTA button is usually a button or anchor
    CTA_BUTTON = "div[role='button']:has-text(''), a[role='link']:has-text('')"
    
    # Images and videos
    IMAGES = "img[src]"
    VIDEOS = "video[src]"
    
    # Platforms (Facebook, Instagram, Messenger, Audience Network)
    PLATFORM_ICONS = "div[aria-label*='Facebook'], div[aria-label*='Instagram'], div[aria-label*='Messenger'], div[aria-label*='Audience Network']"
