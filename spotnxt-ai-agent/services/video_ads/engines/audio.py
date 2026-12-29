"""services/video_ads/engines/audio.py

Audio & Voice Engine — synthesises voice-over via Azure Cognitive Services
Speech (TTS) with native language support, generates SRT captions for
burned-in subtitles, and uploads everything to S3.

Supported languages:
  en-US, ta-IN (Tamil), hi-IN (Hindi), te-IN (Telugu), kn-IN (Kannada),
  ml-IN (Malayalam), bn-IN (Bengali), mr-IN (Marathi), gu-IN (Gujarati)
"""

import asyncio
import logging
import os
import re
import httpx
from typing import Dict, List, Tuple

from config import settings
from services.video_ads.engines.s3_upload import upload_bytes, S3_BUCKET

logger = logging.getLogger(__name__)

# ── Azure Speech voice mapping ──────────────────────────────────────────────
# Each language maps to a high-quality Neural voice optimized for commercials.
_VOICE_MAP = {
    "en-US": "en-US-JennyMultilingualNeural",
    "ta-IN": "ta-IN-PallaviNeural",
    "hi-IN": "hi-IN-SwaraNeural",
    "te-IN": "te-IN-ShrutiNeural",
    "kn-IN": "kn-IN-SapnaNeural",
    "ml-IN": "ml-IN-SobhanaNeural",
    "bn-IN": "bn-IN-TanishaaNeural",
    "mr-IN": "mr-IN-AarohiNeural",
    "gu-IN": "gu-IN-DhwaniNeural",
}

# Emotion → music style mapping used for background music selection
_MUSIC_MAP = {
    "hook":              "energetic-upbeat",
    "problem":           "tension-suspense",
    "solution":          "uplifting-hopeful",
    "value_proposition": "confident-inspiring",
    "cta":               "punchy-decisive",
}


def _clean_script_for_tts(script: str) -> str:
    """Strip structural tags, visual directions, and formatting — extract ONLY
    the spoken voiceover narration that should be read aloud."""
    # Remove segment tags like [HOOK 0-2.5s]
    text = re.sub(r'\[.*?\]', '', script).strip()

    clean_lines = []
    for line in text.split('\n'):
        line = line.strip()
        if not line:
            continue

        lower = line.lower()

        # Skip ALL non-spoken lines (visual directions, on-screen text, stage directions)
        skip_prefixes = (
            'visual cue:', 'visual:', 'on-screen:', 'on screen:',
            'camera:', 'lighting:', 'scene:', 'sfx:', 'sound:',
            'music:', 'transition:', 'cut to:', 'fade',
        )
        if any(lower.startswith(p) for p in skip_prefixes):
            continue

        # Skip lines that are clearly camera/production directions (not spoken)
        direction_keywords = (
            'close-up', 'wide shot', 'tracking shot', 'dolly', 'pan ',
            'neon', 'holographic', 'overlay', 'montage', 'freeze-frame',
            'cinematic', 'ultra-cinematic', 'camera ', 'lens ', 'glow',
        )
        if any(kw in lower for kw in direction_keywords) and not lower.startswith('vo'):
            continue

        # Strip VO:/Voiceover: prefix and surrounding quotes
        line = re.sub(r'^(VO|Voiceover)\s*:\s*', '', line, flags=re.IGNORECASE).strip('"').strip()

        # Skip very short fragments (likely labels or artifacts)
        if len(line) < 3:
            continue

        if line:
            clean_lines.append(line)

    return ' '.join(clean_lines)


def _extract_segments_for_srt(script: str) -> List[Tuple[str, str, str]]:
    """Parse the script into (start_time, end_time, text) tuples for SRT generation.

    Extracts timing from segment tags like [HOOK 0-2.5s] or [VALUE 3-10s].
    Returns a list of (start_srt_time, end_srt_time, spoken_text) tuples.
    """
    # Pattern matches: [SEGMENT_NAME start-ends]
    segment_pattern = re.compile(
        r'\[([A-Z]+)\s+([\d.]+)-([\d.]+)s?\]',
        re.IGNORECASE,
    )

    segments = []
    parts = re.split(r'(\[[A-Z]+\s+[\d.]+-[\d.]+s?\])', script, flags=re.IGNORECASE)

    current_start = None
    current_end = None

    for part in parts:
        match = segment_pattern.match(part.strip())
        if match:
            current_start = float(match.group(2))
            current_end = float(match.group(3))
        elif current_start is not None:
            # This is the text content after a segment tag
            text = part.strip()
            if not text:
                continue
            # Clean the text for subtitles — extract ONLY spoken VO lines
            clean_lines = []
            for line in text.split('\n'):
                line = line.strip()
                if not line:
                    continue
                lower = line.lower()
                # Skip all non-spoken lines
                skip_prefixes = (
                    'visual cue:', 'visual:', 'on-screen:', 'on screen:',
                    'camera:', 'lighting:', 'scene:', 'sfx:', 'sound:',
                    'music:', 'transition:', 'cut to:', 'fade',
                )
                if any(lower.startswith(p) for p in skip_prefixes):
                    continue
                # Skip camera/production direction keywords
                direction_keywords = (
                    'close-up', 'wide shot', 'tracking shot', 'dolly',
                    'neon', 'holographic', 'overlay', 'montage',
                    'freeze-frame', 'cinematic', 'ultra-cinematic',
                    'camera ', 'lens ', 'glow',
                )
                if any(kw in lower for kw in direction_keywords) and not lower.startswith('vo'):
                    continue
                line = re.sub(r'^(VO|Voiceover)\s*:\s*', '', line, flags=re.IGNORECASE).strip('"').strip()
                if line and len(line) >= 3:
                    clean_lines.append(line)
            if clean_lines:
                segments.append((current_start, current_end, ' '.join(clean_lines)))
            current_start = None
            current_end = None

    return segments


def _seconds_to_srt_time(seconds: float) -> str:
    """Convert seconds to SRT time format: HH:MM:SS,mmm"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int((seconds % 1) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def generate_srt(script: str) -> str:
    """Generate an SRT subtitle file content from the script.

    Each segment becomes one subtitle entry timed to match the script's
    segment timing tags.
    """
    segments = _extract_segments_for_srt(script)
    srt_lines = []

    for i, (start, end, text) in enumerate(segments, 1):
        srt_lines.append(str(i))
        srt_lines.append(f"{_seconds_to_srt_time(start)} --> {_seconds_to_srt_time(end)}")
        srt_lines.append(text)
        srt_lines.append("")  # blank line separator

    return '\n'.join(srt_lines)
from typing import Optional


async def _synthesise_voiceover_gpt_audio(script: str, language: str = "en-US") -> Optional[bytes]:
    """Call Azure OpenAI gpt-audio-1.5 model to generate expressive audio directly."""
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_POWERFUL", "").rstrip("/")
    key = os.getenv("AZURE_OPENAI_KEY_POWERFUL", "")
    deployment = "gpt-audio-1.5"

    if not endpoint or not key:
        logger.warning("[Audio] Powerful endpoint or key not configured. Bypassing GPT-Audio.")
        return None

    try:
        from openai import AsyncAzureOpenAI
        import base64

        client = AsyncAzureOpenAI(
            api_key=key,
            api_version="2025-01-01-preview",
            azure_endpoint=endpoint,
        )

        clean_text = _clean_script_for_tts(script)
        
        # Craft a prompt instructing the voice model on accent, pronunciation and tone
        if "ta" in language.lower():
            prompt = (
                "You are a professional Tamil voiceover artist recording a TV commercial. "
                "You are in a recording studio. Read ONLY the script below out loud. "
                "Use perfect native Chennai Tamil pronunciation with natural rhythm and pauses. "
                "Deliver with high energy and confidence — like a premium tech startup ad on Sun TV. "
                "CRITICAL: Do NOT describe any visuals, scenes, cameras, or lighting. "
                "Do NOT say anything that is not in the script. Just read the words naturally.\n\n"
                f"Script to read:\n{clean_text}"
            )
        elif "hi" in language.lower():
            prompt = (
                "You are a professional Hindi voiceover artist recording a TV commercial. "
                "You are in a recording studio. Read ONLY the script below out loud. "
                "Use perfect native Hindi pronunciation with natural rhythm and pauses. "
                "Deliver with high energy and confidence — like a premium Bollywood-style tech ad. "
                "CRITICAL: Do NOT describe any visuals, scenes, cameras, or lighting. "
                "Do NOT say anything that is not in the script. Just read the words naturally.\n\n"
                f"Script to read:\n{clean_text}"
            )
        else:
            prompt = (
                "You are a professional voiceover artist recording a TV commercial in a studio. "
                "Read ONLY the script below out loud with high-energy, premium tech-commercial delivery. "
                "CRITICAL: Do NOT describe any visuals, scenes, cameras, or lighting. "
                "Do NOT say anything that is not in the script. Just read the words naturally.\n\n"
                f"Script to read:\n{clean_text}"
            )

        logger.info(
            "[Audio] Calling Azure GPT-Audio-1.5 (%s, lang=%s) for voiceover",
            deployment, language
        )

        response = await client.chat.completions.create(
            model=deployment,
            modalities=["text", "audio"],
            audio={"voice": "alloy", "format": "mp3"},
            messages=[
                {"role": "user", "content": prompt}
            ]
        )

        message = response.choices[0].message
        if hasattr(message, "audio") and message.audio:
            audio_data = getattr(message.audio, "data", None)
            if audio_data:
                logger.info("[Audio] Successfully generated voiceover using GPT-Audio-1.5")
                return base64.b64decode(audio_data)
        
        logger.warning("[Audio] GPT-Audio response completed but returned no audio data.")
        return None

    except Exception as e:
        logger.warning("[Audio] GPT-Audio-1.5 voiceover synthesis failed: %s. Falling back to Azure Speech.", e)
        return None


async def _synthesise_voiceover(script: str, voice_name: str, language: str = "en-US") -> bytes:
    """Call Azure Cognitive Services Speech REST API and return raw MP3 bytes.

    Supports any language that Azure Speech has neural voices for.
    """
    endpoint = os.getenv("AZURE_SPEECH_ENDPOINT", "").rstrip("/")
    api_key  = os.getenv("AZURE_SPEECH_KEY", "")

    if not endpoint or not api_key:
        raise RuntimeError(
            "AZURE_SPEECH_ENDPOINT or AZURE_SPEECH_KEY is not set in .env"
        )

    tts_url = f"{endpoint}/tts/cognitiveservices/v1"

    clean_text = _clean_script_for_tts(script)
    logger.info("[Audio] Clean TTS input (%d chars, lang=%s): %s", len(clean_text), language, clean_text[:120])

    # Determine the xml:lang from the language tag
    xml_lang = language if "-" in language else "en-US"

    # Build SSML payload — Azure Speech requires SSML for full control
    ssml = (
        f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{xml_lang}">'
        f'<voice name="{voice_name}">'
        f'<prosody rate="+5%" pitch="+0%">{clean_text}</prosody>'
        '</voice>'
        '</speak>'
    )

    headers = {
        "Ocp-Apim-Subscription-Key": api_key,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "audio-16khz-128kbitrate-mono-mp3",
        "User-Agent": "SpotNXT-VideoAds",
    }

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(tts_url, content=ssml, headers=headers)
        if response.status_code != 200:
            raise RuntimeError(
                f"Azure Speech TTS error {response.status_code}: {response.text[:300]}"
            )
        if len(response.content) < 100:
            raise RuntimeError("Azure Speech TTS returned suspiciously small audio.")
        return response.content   # raw MP3 bytes


class AudioEngine:
    """Synthesises voice-over + SRT captions via Azure Speech Service."""

    @classmethod
    async def synthesise(cls, script: str, workflow_id: str, language: str = "en-US") -> Dict:
        """Generate voice-over and SRT captions, upload to S3, return audio spec dict.

        Args:
            script:      The marketing script.
            workflow_id: Workflow UUID string for S3 path namespacing.
            language:    IETF language tag (e.g. 'ta-IN', 'en-US').
        Returns:
            Dict with ``voiceover_url``, ``srt_url``, ``mixed_audio_url``,
            ``voice_id``, ``music_style``, ``language``.
        """
        # Select the right voice for the language
        voice_id    = _VOICE_MAP.get(language, _VOICE_MAP["en-US"])
        music_style = _MUSIC_MAP.get("solution", "neutral-ambient")

        base_blob = f"{workflow_id}/audio"
        voiceover_url   = None
        srt_url         = None
        music_url       = f"s3://{S3_BUCKET}/video-ads/{base_blob}/background_music.mp3"
        mixed_audio_url = None

        # ── Voice-over generation ────────────────────────────
        try:
            # 1. Try GPT Audio first (most natural, emotional, supports accent/tone directions)
            mp3_bytes = await _synthesise_voiceover_gpt_audio(script, language)

            # 2. Fall back to standard Azure Speech TTS if GPT Audio failed
            if not mp3_bytes:
                logger.info(
                    "[Audio] Calling Azure Speech TTS (voice=%s, lang=%s, workflow=%s)",
                    voice_id, language, workflow_id,
                )
                mp3_bytes = await _synthesise_voiceover(script, voice_id, language)

            voiceover_url = await upload_bytes(
                data=mp3_bytes,
                destination_blob=f"{base_blob}/voiceover.mp3",
                content_type="audio/mpeg",
            )
            mixed_audio_url = voiceover_url
            logger.info("[Audio] Voice-over uploaded: %s", voiceover_url)
        except Exception as exc:
            logger.error(
                "[Audio] Voiceover generation failed: %s — no audio will be included.", exc
            )
            voiceover_url   = None
            mixed_audio_url = None

        # ── SRT Caption Generation ─────────────────────────────────────────
        try:
            srt_content = generate_srt(script)
            if srt_content.strip():
                srt_bytes = srt_content.encode("utf-8")
                srt_url = await upload_bytes(
                    data=srt_bytes,
                    destination_blob=f"{base_blob}/captions.srt",
                    content_type="text/plain",
                )
                logger.info("[Audio] SRT captions uploaded: %s", srt_url)
            else:
                logger.warning("[Audio] No segments found for SRT — skipping captions.")
        except Exception as exc:
            logger.error("[Audio] SRT generation failed: %s", exc)

        return {
            "voice_id":        voice_id,
            "language":        language,
            "music_style":     music_style,
            "voiceover_url":   voiceover_url,
            "srt_url":         srt_url,
            "music_url":       music_url,
            "mixed_audio_url": mixed_audio_url,
            "duration_sec":    15,
        }
