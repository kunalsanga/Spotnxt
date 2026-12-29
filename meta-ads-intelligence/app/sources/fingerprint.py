"""Browser fingerprint generation for Meta Ads source.

Generates randomized but internally-consistent browser identity data
(User-Agent, sec-ch-ua, platform, viewport, DPR) so that each session
looks like a real, distinct Chrome visit.  All fields within a
fingerprint are internally consistent — the Chrome version in the
User-Agent matches sec-ch-ua, and the platform matches sec-ch-ua-platform.
"""
from __future__ import annotations

import logging
import random
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Chrome version pool (recent major versions)
CHROME_VERSIONS: list[tuple[str, str]] = [
    ("140", "140.0.7200.110"),
    ("141", "141.0.7300.120"),
    ("142", "142.0.7400.100"),
    ("143", "143.0.7499.169"),
    ("144", "144.0.7559.109"),
    ("145", "145.0.7632.110"),
]

# Platform definitions: (ua_os_string, sec_ch_ua_platform, platform_version)
PLATFORMS: list[dict[str, str]] = [
    {
        "ua_os": "Windows NT 10.0; Win64; x64",
        "sec_ch_ua_platform": '"Windows"',
        "platform_version": '"15.0.0"',
    },
    {
        "ua_os": "Macintosh; Intel Mac OS X 10_15_7",
        "sec_ch_ua_platform": '"macOS"',
        "platform_version": '"14.5.0"',
    },
    {
        "ua_os": "Windows NT 10.0; Win64; x64",
        "sec_ch_ua_platform": '"Windows"',
        "platform_version": '"10.0.0"',
    },
]

VIEWPORTS: list[tuple[int, int]] = [
    (1366, 768),
    (1440, 900),
    (1536, 864),
    (1920, 1080),
    (2560, 1440),
    (1280, 720),
]

DPR_VALUES: list[float] = [1, 1.25, 1.5, 2]

# "Not A Brand" hint variations used in sec-ch-ua
NOT_A_BRAND_HINTS: list[tuple[str, str]] = [
    ("Not_A Brand", "24"),
    ("Not/A)Brand", "8"),
    ("Not.A/Brand", "8"),
    ("Not A(Brand", "99"),
]


@dataclass
class BrowserFingerprint:
    """A consistent browser fingerprint for a session."""

    user_agent: str
    sec_ch_ua: str
    sec_ch_ua_full_version_list: str
    sec_ch_ua_platform: str
    sec_ch_ua_platform_version: str
    sec_ch_ua_mobile: str
    viewport_width: int
    viewport_height: int
    dpr: float
    chrome_major: str
    chrome_full: str

    # ------------------------------------------------------------------
    # Header sets
    # ------------------------------------------------------------------
    def get_default_headers(self) -> dict[str, str]:
        """Headers for a page-load (navigation) request."""
        return {
            "accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "image/avif,image/webp,image/apng,*/*;q=0.8,"
                "application/signed-exchange;v=b3;q=0.7"
            ),
            "accept-language": "en-US,en;q=0.9",
            "cache-control": "max-age=0",
            "dpr": str(self.dpr),
            "sec-ch-prefers-color-scheme": "light",
            "sec-ch-ua": self.sec_ch_ua,
            "sec-ch-ua-full-version-list": self.sec_ch_ua_full_version_list,
            "sec-ch-ua-mobile": self.sec_ch_ua_mobile,
            "sec-ch-ua-model": '""',
            "sec-ch-ua-platform": self.sec_ch_ua_platform,
            "sec-ch-ua-platform-version": self.sec_ch_ua_platform_version,
            "sec-fetch-dest": "document",
            "sec-fetch-mode": "navigate",
            "sec-fetch-site": "none",
            "sec-fetch-user": "?1",
            "upgrade-insecure-requests": "1",
            "user-agent": self.user_agent,
            "viewport-width": str(self.viewport_width),
        }

    def get_graphql_headers(self) -> dict[str, str]:
        """Headers for a GraphQL XHR request."""
        return {
            "accept": "*/*",
            "accept-language": "en-US,en;q=0.9",
            "content-type": "application/x-www-form-urlencoded",
            "origin": "https://www.facebook.com",
            "sec-ch-prefers-color-scheme": "light",
            "sec-ch-ua": self.sec_ch_ua,
            "sec-ch-ua-mobile": self.sec_ch_ua_mobile,
            "sec-ch-ua-platform": self.sec_ch_ua_platform,
            "sec-ch-ua-platform-version": self.sec_ch_ua_platform_version,
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",
            "user-agent": self.user_agent,
            "x-asbd-id": "359341",
        }


def generate_fingerprint() -> BrowserFingerprint:
    """Generate a randomized but internally-consistent browser fingerprint."""
    chrome_major, chrome_full = random.choice(CHROME_VERSIONS)
    platform = random.choice(PLATFORMS)
    viewport_width, viewport_height = random.choice(VIEWPORTS)
    dpr = random.choice(DPR_VALUES)
    nab_name, nab_version = random.choice(NOT_A_BRAND_HINTS)

    user_agent = (
        f"Mozilla/5.0 ({platform['ua_os']}) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{chrome_major}.0.0.0 Safari/537.36"
    )
    sec_ch_ua = (
        f'"Google Chrome";v="{chrome_major}", '
        f'"Chromium";v="{chrome_major}", '
        f'"{nab_name}";v="{nab_version}"'
    )
    sec_ch_ua_full_version_list = (
        f'"Google Chrome";v="{chrome_full}", '
        f'"Chromium";v="{chrome_full}", '
        f'"{nab_name}";v="{nab_version}.0.0.0"'
    )

    fingerprint = BrowserFingerprint(
        user_agent=user_agent,
        sec_ch_ua=sec_ch_ua,
        sec_ch_ua_full_version_list=sec_ch_ua_full_version_list,
        sec_ch_ua_platform=platform["sec_ch_ua_platform"],
        sec_ch_ua_platform_version=platform["platform_version"],
        sec_ch_ua_mobile="?0",
        viewport_width=viewport_width,
        viewport_height=viewport_height,
        dpr=dpr,
        chrome_major=chrome_major,
        chrome_full=chrome_full,
    )
    logger.debug(
        "Generated fingerprint: Chrome/%s %sx%s DPR=%s",
        chrome_major, viewport_width, viewport_height, dpr,
    )
    return fingerprint
