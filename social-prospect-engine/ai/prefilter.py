import re
from models.prospect import Post

# Patterns that confidently identify noise/non-ICP that should be pre-filtered.
# These are people SELLING services, not people HAVING problems.
# We keep these aggressive to avoid wasting LLM calls on agencies.
EXCLUSION_PATTERNS = [
    r"\b(hiring media buyer|looking for media buyer|need a media buyer)\b",
    r"\b(we help.*brands|we help.*ecom|we help.*fix|our agency|my agency)\b.*\bDM|link in bio|check us out\b",
    r"\b(meta employee|facebook employee|working at meta)\b",
    r"\b(crypto|web3|nft|betting|porn)\b",
]

compiled_patterns = [re.compile(p, re.IGNORECASE) for p in EXCLUSION_PATTERNS]

# Minimum text length to be worth analyzing
MIN_TEXT_LENGTH = 10

def validate_post(post: Post) -> tuple:
    """
    Validates a post for basic data quality.
    Returns (is_valid: bool, reason: str or None).
    """
    if not post.text or len(post.text.strip()) < MIN_TEXT_LENGTH:
        return False, "Post text is empty or too short"
    if not post.platform_post_id:
        return False, "Missing post ID"
    if not post.profile:
        return False, "Missing author profile"
    if not post.profile.username:
        return False, "Missing author username"
    return True, None

def is_noise(post: Post) -> bool:
    """
    Returns True if the post or profile obviously hits an exclusion rule.
    Only reject genuinely irrelevant/aggressive-sell content.
    """
    text_to_check = f"{post.text} {post.profile.bio or ''} {post.profile.name or ''}"
    
    for pattern in compiled_patterns:
        if pattern.search(text_to_check):
            return True
            
    return False
