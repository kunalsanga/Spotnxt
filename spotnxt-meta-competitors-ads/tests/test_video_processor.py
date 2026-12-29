import pytest
from services.video_processor import VideoProcessor


@pytest.mark.asyncio
async def test_extract_frames_invalid_url():
    # Empty URL
    frames = await VideoProcessor.extract_frames_as_base64("")
    assert frames == []

    # Non-HTTP URL
    frames = await VideoProcessor.extract_frames_as_base64("ftp://example.com/video.mp4")
    assert frames == []


@pytest.mark.asyncio
async def test_extract_frames_non_existent_domain():
    # Non-existent server should fail gracefully with empty list without crashing
    frames = await VideoProcessor.extract_frames_as_base64("https://invalid-non-existent-domain-12345.com/ad.mp4", timeout=1.0)
    assert frames == []
