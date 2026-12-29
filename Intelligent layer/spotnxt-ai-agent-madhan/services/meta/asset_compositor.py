# services/meta/asset_compositor.py
"""
Creative Asset Compositing Service

Handles:
1. Background removal from user-uploaded subject photos (rembg)
2. AI background generation via FLUX.2
3. Final ad compositing: subject + background + logo + text (Pillow)
"""

import base64
import io
import logging
import os
from typing import Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Step 1: Background Removal
# ---------------------------------------------------------------------------

def remove_background(image_bytes: bytes) -> bytes:
    """
    Remove the background from a subject photo using rembg.
    Returns PNG bytes with transparent background.
    The subject's face and body are 100% unmodified.
    """
    try:
        from rembg import remove
        result = remove(image_bytes)
        log.info("[COMPOSITOR] Background removed successfully.")
        return result
    except ImportError:
        log.error("[COMPOSITOR] rembg not installed. Run: pip install rembg")
        raise RuntimeError("rembg library not available. Please install it.")
    except Exception as e:
        log.error(f"[COMPOSITOR] Background removal failed: {e}")
        raise


# ---------------------------------------------------------------------------
# Step 2: Generate AI Background via DALL-E (Azure OpenAI)
# ---------------------------------------------------------------------------

async def generate_background(background_prompt: str, width: int = 1024, height: int = 1024) -> bytes:
    """
    Generates a background image using DALL-E (Azure OpenAI).
    Returns raw PNG/JPEG bytes.
    """
    from services.meta.image_generator import generate_dalle_image_b64

    b64 = await generate_dalle_image_b64(prompt=background_prompt, width=width, height=height)
    if not b64:
        raise RuntimeError("DALL-E returned no image data for background generation.")

    image_bytes = base64.b64decode(b64)
    log.info("[COMPOSITOR] Background generated via DALL-E.")
    return image_bytes


# ---------------------------------------------------------------------------
# Step 3: Composite Ad — Layer background + subject + logo + text
# ---------------------------------------------------------------------------

def composite_ad(
    background_bytes: bytes,
    subject_bytes: Optional[bytes],
    logo_bytes:   Optional[bytes],
    headline:     str = "",
    sub_text:     str = "",
    width:        int = 1080,
    height:       int = 1080,
) -> bytes:
    """
    Assembles the final ad image by compositing:
      Layer 1 (back)   — AI-generated background
      Layer 2 (middle) — Subject (face-preserved, transparent-bg PNG)
      Layer 3 (top)    — Logo (stamped top-right)
      Layer 4 (top)    — Headline + sub-text overlaid

    Returns final ad as PNG bytes.
    """
    # --- Layer 1: Background ---
    bg = Image.open(io.BytesIO(background_bytes)).convert("RGBA")
    bg = bg.resize((width, height), Image.LANCZOS)
    canvas = bg.copy()

    # --- Layer 2: Subject (if provided) ---
    if subject_bytes:
        subject = Image.open(io.BytesIO(subject_bytes)).convert("RGBA")
        # Scale subject to 70% of canvas height, preserve aspect ratio
        target_h = int(height * 0.70)
        ratio     = target_h / subject.height
        target_w  = int(subject.width * ratio)
        subject   = subject.resize((target_w, target_h), Image.LANCZOS)

        # Position subject: horizontally centered, aligned to bottom
        x = (width - target_w) // 2
        y = height - target_h - 20  # 20px from bottom
        canvas.paste(subject, (x, y), subject)
        log.info(f"[COMPOSITOR] Subject pasted at ({x},{y}) size ({target_w}x{target_h})")

    # --- Layer 3: Logo (if provided) ---
    if logo_bytes:
        logo = Image.open(io.BytesIO(logo_bytes)).convert("RGBA")
        # Scale logo to max 150px wide, preserve aspect ratio
        max_logo_w = 150
        logo_ratio  = max_logo_w / logo.width
        logo_h      = int(logo.height * logo_ratio)
        logo        = logo.resize((max_logo_w, logo_h), Image.LANCZOS)

        # Position: top-right, 20px padding
        lx = width  - max_logo_w - 20
        ly = 20
        canvas.paste(logo, (lx, ly), logo)
        log.info(f"[COMPOSITOR] Logo stamped at top-right ({lx},{ly})")

    # --- Layer 4: Text Overlays ---
    draw   = ImageDraw.Draw(canvas)

    # Semi-transparent gradient banner at bottom for text readability
    banner_h = 200
    banner = Image.new("RGBA", (width, banner_h), (0, 0, 0, 150))
    canvas.paste(banner, (0, height - banner_h), banner)

    # Font loading (falls back to default if custom font not available)
    def _load_font(size: int):
        font_paths = [
            "C:/Windows/Fonts/arialbd.ttf",   # Windows bold
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",  # Linux
        ]
        for path in font_paths:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        return ImageFont.load_default()

    # Headline text (large, white, bold)
    if headline:
        font_h = _load_font(52)
        # Get text size to center it
        bbox   = draw.textbbox((0, 0), headline, font=font_h)
        text_w = bbox[2] - bbox[0]
        tx     = (width - text_w) // 2
        ty     = height - banner_h + 20
        draw.text((tx + 2, ty + 2), headline, font=font_h, fill=(0, 0, 0, 200))  # shadow
        draw.text((tx, ty), headline, font=font_h, fill=(255, 255, 255, 255))
        log.info(f"[COMPOSITOR] Headline written: '{headline}'")

    # Sub-text (smaller, slightly transparent)
    if sub_text:
        font_s = _load_font(30)
        bbox   = draw.textbbox((0, 0), sub_text, font=font_s)
        text_w = bbox[2] - bbox[0]
        tx     = (width - text_w) // 2
        ty     = height - banner_h + 90
        draw.text((tx + 1, ty + 1), sub_text, font=font_s, fill=(0, 0, 0, 180))
        draw.text((tx, ty), sub_text, font=font_s, fill=(220, 220, 220, 255))
        log.info(f"[COMPOSITOR] Sub-text written: '{sub_text}'")

    # --- Output ---
    out = io.BytesIO()
    canvas = canvas.convert("RGB")  # Convert back for JPEG compatibility
    canvas.save(out, format="PNG")
    out.seek(0)
    return out.read()


# ---------------------------------------------------------------------------
# Convenience: Encode result as base64 for API response
# ---------------------------------------------------------------------------

def image_bytes_to_b64(image_bytes: bytes) -> str:
    return base64.b64encode(image_bytes).decode("utf-8")
