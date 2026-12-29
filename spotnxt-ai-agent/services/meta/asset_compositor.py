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

from PIL import Image, ImageDraw, ImageFont, ImageFilter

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

async def generate_background(background_prompt: str, width: int = 1024, height: int = 1024, user_tier: str = "STARTER") -> bytes:
    """
    Generates a background image.
    Routes to Gemini for STARTER, and DALL-E for GROWTH/ENTERPRISE.
    """
    from services.meta.image_generator import generate_dalle_image_b64, generate_gemini_image_b64

    # --- ROUTING LOGIC ---
    if user_tier == "STARTER":
        log.info(f"[COMPOSITOR] STARTER tier detected. Routing to Gemini for image generation.")
        b64 = await generate_gemini_image_b64(prompt=background_prompt, width=width, height=height)
        if not b64:
            raise RuntimeError("Gemini returned no image data for background generation.")
        log.info("[COMPOSITOR] Background generated via Gemini.")
    else:
        log.info(f"[COMPOSITOR] {user_tier} tier detected. Routing to Premium DALL-E for image generation.")
        b64 = await generate_dalle_image_b64(prompt=background_prompt)
        if not b64:
            raise RuntimeError("DALL-E returned no image data for background generation.")
        log.info("[COMPOSITOR] Background generated via DALL-E.")

    image_bytes = base64.b64decode(b64)
    return image_bytes


async def generate_brand_creative(
    brand_profile: dict,
    image_prompt: str,
    logo_bytes: Optional[bytes] = None,
    logo_filename: str = "logo.png",
    size: str = "1024x1024",
) -> bytes:
    """
    AI-first brand-aware creative generation using gpt-image-2.

    Two paths:
    1. WITH logo_bytes  → Uses /images/edits endpoint (multipart/form-data).
                          The actual logo image is passed to the AI so it can
                          place it accurately in the creative.
    2. WITHOUT logo_bytes → Fallback: uses /images/generations with a text-only
                          prompt that explicitly instructs the AI to render the
                          brand name as prominent typography in the creative.

    STARTER tier should NOT call this function — use generate_background() + composite_ad() instead.

    Args:
        brand_profile:  Dict with keys: name, colors, adjectives, market_positioning, primary_font
        image_prompt:   Campaign-specific creative prompt (from AI campaign generator per-ad)
        logo_bytes:     Raw bytes of the brand logo image (PNG or JPG). None triggers fallback.
        logo_filename:  Original filename of the logo for MIME-type detection.
        size:           Image dimensions string, e.g. "1024x1024".

    Returns:
        Raw image bytes of the generated creative.
    """
    from services.meta.image_generator import edit_dalle_with_logo_b64, generate_dalle_image_b64

    # --- Extract brand fields ---
    brand_name          = brand_profile.get("name", "")
    colors              = brand_profile.get("colors") or []
    adjectives          = brand_profile.get("adjectives") or []
    market_positioning  = brand_profile.get("market_positioning", "")
    primary_font        = brand_profile.get("primary_font", "Inter")

    contact_info        = brand_profile.get("contact_info", "")

    color_str       = ", ".join(colors) if colors else "brand-appropriate colors"
    adjective_str   = ", ".join(adjectives) if adjectives else "premium"

    # --- Build the full brand-injected prompt ---
    brand_context = (
        f"Brand Name: {brand_name}. "
        f"Brand Colors: {color_str} — use ONLY these exact colors throughout the creative. "
        f"Brand Personality: {adjective_str}. "
        f"Market Positioning: {market_positioning}. "
        f"Typography: Use a font style consistent with {primary_font}. "
    )
    
    if contact_info:
        brand_context += f"Contact Info: {contact_info} (Render this cleanly and legibly at the bottom of the creative). "


    if logo_bytes:
        # WITH LOGO — edit endpoint: AI uses logo as visual reference
        logo_instruction = (
            "The brand logo is provided as the input image. "
            "Incorporate it prominently and accurately in the top-right corner of the ad creative. "
            "Do NOT distort, recolor, or modify the logo — preserve it exactly as provided. "
            "Render it cleanly on the background with sufficient contrast. "
        )
        full_prompt = (
            f"{brand_context}"
            f"{logo_instruction}"
            f"Creative direction: {image_prompt} "
            "The final result must be a professional, high-converting social media ad creative "
            "that stops the scroll and feels 100% on-brand."
        )

        log.info(f"[BRAND CREATIVE] Generating with logo via gpt-image-2 edits for brand '{brand_name}'.")
        b64 = await edit_dalle_with_logo_b64(
            prompt=full_prompt,
            logo_bytes=logo_bytes,
            logo_filename=logo_filename,
            size=size,
        )

        if b64:
            log.info(f"[BRAND CREATIVE] ✅ Creative generated via image edits for brand '{brand_name}'.")
            return base64.b64decode(b64)

        # Edit failed — fall through to text-only fallback
        log.warning("[BRAND CREATIVE] Image edit failed. Falling back to text-only generation.")

    # WITHOUT LOGO (or edit fallback) — text-only generation with brand name as typography
    brand_name_instruction = (
        f"Render the text '{brand_name}' prominently as clean, bold typography in the top-right "
        f"corner of the ad creative to serve as the brand identity. "
        f"Use {primary_font} font style. Ensure it contrasts clearly against the background. "
    ) if brand_name else ""

    full_prompt_text_only = (
        f"{brand_context}"
        f"{brand_name_instruction}"
        f"Creative direction: {image_prompt} "
        "The final result must be a professional, high-converting social media ad creative "
        "that stops the scroll and feels 100% on-brand."
    )

    log.info(f"[BRAND CREATIVE] Generating text-only brand creative for '{brand_name}' (no logo).")
    b64 = await generate_dalle_image_b64(prompt=full_prompt_text_only)

    if not b64:
        raise RuntimeError(
            f"[BRAND CREATIVE] Both gpt-image-2 edit and text-only generation failed for brand '{brand_name}'."
        )

    log.info(f"[BRAND CREATIVE] ✅ Text-only brand creative generated for '{brand_name}'.")
    return base64.b64decode(b64)




# ---------------------------------------------------------------------------
# Step 3: Composite Ad — Layer background + subject + logo + text
# ---------------------------------------------------------------------------

def hex_to_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    """Convert hex string (e.g. #FFFFFF or #FFF) to RGBA tuple."""
    hex_color = hex_color.lstrip('#')
    if len(hex_color) == 3:
        hex_color = ''.join([c*2 for c in hex_color])
    if len(hex_color) == 6:
        return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4)) + (alpha,)
    elif len(hex_color) == 8:
        return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4, 6))
    return (0, 0, 0, alpha)

def composite_ad(
    background_bytes: bytes,
    subject_bytes: Optional[bytes],
    logo_bytes:   Optional[bytes],
    headline:     str = "",
    sub_text:     str = "",
    width:        int = 1080,
    height:       int = 1080,
    brand_colors: Optional[list] = None,
    brand_font:   Optional[str] = None,
    brand_name:   str = "",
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
        try:
            logo = Image.open(io.BytesIO(logo_bytes)).convert("RGBA")
            # Scale logo to max 220px wide for crystal clarity, preserve aspect ratio
            max_logo_w = 220
            logo_ratio  = max_logo_w / logo.width
            logo_h      = int(logo.height * logo_ratio)
            logo        = logo.resize((max_logo_w, logo_h), Image.LANCZOS)

            # Position: top-right, 30px padding
            lx = width  - max_logo_w - 30
            ly = 30
            
            # Generate a drop shadow to ensure logo pops cleanly on any background
            shadow = Image.new("RGBA", logo.size, (0, 0, 0, 0))
            shadow_mask = logo.split()[3].point(lambda p: p * 0.7)  # 70% opacity
            shadow.paste((0, 0, 0, 255), (0, 0), shadow_mask)
            shadow = shadow.filter(ImageFilter.GaussianBlur(8))
            
            # Paste shadow first (offset slightly), then logo
            canvas.paste(shadow, (lx + 4, ly + 6), shadow)
            canvas.paste(logo, (lx, ly), logo)
            
            log.info(f"[COMPOSITOR] Crystal-clear logo with shadow stamped at ({lx},{ly})")
        except Exception as e:
            log.warning(f"[COMPOSITOR] Failed to composite logo: {e}")
    elif brand_name:
        # Fallback to stamping Brand Name text if logo is missing
        draw_temp = ImageDraw.Draw(canvas)
        # Font loading inner function (redefined or just hardcode basic for logo)
        def _get_logo_font(size):
            paths = ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
            for p in paths:
                if os.path.exists(p): return ImageFont.truetype(p, size)
            return ImageFont.load_default()
        
        logo_font = _get_logo_font(40)
        bbox = draw_temp.textbbox((0, 0), brand_name, font=logo_font)
        text_w = bbox[2] - bbox[0]
        lx = width - text_w - 30
        ly = 30
        # Draw shadow then text (default white)
        draw_temp.text((lx + 2, ly + 2), brand_name, font=logo_font, fill=(0, 0, 0, 180))
        draw_temp.text((lx, ly), brand_name, font=logo_font, fill=(255, 255, 255, 255))
        log.info(f"[COMPOSITOR] Brand name '{brand_name}' stamped at top-right.")

    # --- Layer 4: Text Overlays ---
    draw   = ImageDraw.Draw(canvas)

    # Brand Colors setup
    banner_color = (0, 0, 0, 150)
    headline_color = (255, 255, 255, 255)
    subtext_color = (220, 220, 220, 255)
    
    if brand_colors and len(brand_colors) >= 2:
        banner_color = hex_to_rgba(brand_colors[0], 200) # Primary color for banner
        headline_color = hex_to_rgba(brand_colors[1], 255) # Secondary color for text
        if len(brand_colors) >= 3:
            subtext_color = hex_to_rgba(brand_colors[2], 255)

    # Semi-transparent gradient banner at bottom for text readability (only if text exists)
    if headline or sub_text:
        banner_h = 200
        banner = Image.new("RGBA", (width, banner_h), banner_color)
        canvas.paste(banner, (0, height - banner_h), banner)

    # Font loading (falls back to default if custom font not available)
    def _load_font(size: int):
        font_paths = [
            "C:/Windows/Fonts/arialbd.ttf",   # Windows bold
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",  # Linux
        ]
        
        # Try to load custom brand font if provided
        if brand_font:
            # Check common local paths or fallbacks based on font name
            custom_path = f"C:/Windows/Fonts/{brand_font.lower().replace(' ', '')}.ttf"
            if os.path.exists(custom_path):
                return ImageFont.truetype(custom_path, size)
            
        for path in font_paths:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        return ImageFont.load_default()

    # Headline text (large, bold)
    if headline:
        font_h = _load_font(52)
        # Get text size to center it
        bbox   = draw.textbbox((0, 0), headline, font=font_h)
        text_w = bbox[2] - bbox[0]
        tx     = (width - text_w) // 2
        ty     = height - banner_h + 20
        draw.text((tx + 2, ty + 2), headline, font=font_h, fill=(0, 0, 0, 200))  # shadow
        draw.text((tx, ty), headline, font=font_h, fill=headline_color)
        log.info(f"[COMPOSITOR] Headline written: '{headline}'")

    # Sub-text (smaller, slightly transparent)
    if sub_text:
        font_s = _load_font(30)
        bbox   = draw.textbbox((0, 0), sub_text, font=font_s)
        text_w = bbox[2] - bbox[0]
        tx     = (width - text_w) // 2
        ty     = height - banner_h + 90
        draw.text((tx + 1, ty + 1), sub_text, font=font_s, fill=(0, 0, 0, 180))
        draw.text((tx, ty), sub_text, font=font_s, fill=subtext_color)
        log.info(f"[COMPOSITOR] Sub-text written: '{sub_text}'")

    # --- Output ---
    out = io.BytesIO()
    canvas = canvas.convert("RGB")  # Convert back for JPEG compatibility
    canvas.save(out, format="PNG")
    out.seek(0)
    return out.read()


def composite_framed_ad(
    background_bytes: bytes,
    logo_bytes: Optional[bytes],
    width: int = 1080,
    height: int = 1080,
    brand_colors: Optional[list] = None,
    brand_font: Optional[str] = None,
    brand_name: str = ""
) -> bytes:
    """
    Creates a professional branded template layout:
    - Solid background frame using brand colors
    - AI-generated image is placed cleanly inside, scaled to fit
    - Logo is placed in the top header bar, guaranteeing no overlap
    """
    # 1. Determine frame color (dark sleek fallback if no brand color)
    frame_color = (20, 20, 20, 255)
    if brand_colors and len(brand_colors) > 0:
        frame_color = hex_to_rgba(brand_colors[0], 255)
        
    canvas = Image.new("RGBA", (width, height), frame_color)
    
    # 2. Process AI Image (scale to fit leaving a header and margins)
    header_h = 140
    margin = 40
    
    available_w = width - (margin * 2)
    available_h = height - header_h - margin
    
    bg = Image.open(io.BytesIO(background_bytes)).convert("RGBA")
    
    # Scale AI image uniformly to fit available space
    ratio = min(available_w / bg.width, available_h / bg.height)
    new_w = int(bg.width * ratio)
    new_h = int(bg.height * ratio)
    
    bg = bg.resize((new_w, new_h), Image.LANCZOS)
    
    # Center horizontally
    x = (width - new_w) // 2
    y = header_h
    
    # Optional: Draw a subtle shadow or border behind the image
    # For a premium look, we'll just paste it cleanly
    canvas.paste(bg, (x, y), bg)
    
    # 3. Process Logo (Top Header Bar)
    draw = ImageDraw.Draw(canvas)
    
    if logo_bytes:
        try:
            logo = Image.open(io.BytesIO(logo_bytes)).convert("RGBA")
            # Scale logo to fit comfortably in header
            max_logo_h = header_h - 40  # 20px padding top/bottom
            max_logo_w = width - (margin * 2)
            
            logo_ratio = min(max_logo_w / logo.width, max_logo_h / logo.height)
            logo_w = int(logo.width * logo_ratio)
            logo_h = int(logo.height * logo_ratio)
            
            logo = logo.resize((logo_w, logo_h), Image.LANCZOS)
            
            # Align left with the image margin
            lx = x
            ly = (header_h - logo_h) // 2
            canvas.paste(logo, (lx, ly), logo)
            log.info(f"[COMPOSITOR] Framed logo stamped at ({lx},{ly})")
        except Exception as e:
            log.warning(f"[COMPOSITOR] Failed to composite framed logo: {e}")
    elif brand_name:
        def _load_font(size: int):
            paths = ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
            for p in paths:
                if os.path.exists(p): return ImageFont.truetype(p, size)
            return ImageFont.load_default()
            
        logo_font = _load_font(50)
        # Choose text color based on background brightness (simple heuristic: if white, use black, else white)
        # We will just default to white since we picked a dark fallback, or use a contrasting color
        fill_color = (255, 255, 255, 255)
        
        lx = x
        ly = 40
        draw.text((lx, ly), brand_name, font=logo_font, fill=fill_color)
        
    # --- Output ---
    out = io.BytesIO()
    canvas = canvas.convert("RGB")
    canvas.save(out, format="PNG")
    out.seek(0)
    return out.read()


# ---------------------------------------------------------------------------
# Convenience: Encode result as base64 for API response
# ---------------------------------------------------------------------------

def image_bytes_to_b64(image_bytes: bytes) -> str:
    return base64.b64encode(image_bytes).decode("utf-8")
