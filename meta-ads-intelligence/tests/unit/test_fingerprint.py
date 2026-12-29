"""BrowserFingerprint unit tests."""
from __future__ import annotations

from app.sources.fingerprint import (
    BrowserFingerprint,
    generate_fingerprint,
)


class TestFingerprintGeneration:
    def test_generate_returns_fingerprint(self) -> None:
        fp = generate_fingerprint()
        assert isinstance(fp, BrowserFingerprint)

    def test_user_agent_contains_chrome(self) -> None:
        fp = generate_fingerprint()
        assert "Chrome/" in fp.user_agent
        assert "Safari/537.36" in fp.user_agent

    def test_sec_ch_ua_matches_user_agent_version(self) -> None:
        fp = generate_fingerprint()
        assert fp.chrome_major in fp.sec_ch_ua
        assert fp.chrome_full in fp.sec_ch_ua_full_version_list

    def test_sec_ch_ua_mobile_is_zero(self) -> None:
        fp = generate_fingerprint()
        assert fp.sec_ch_ua_mobile == "?0"

    def test_default_headers_include_sec_ch_ua(self) -> None:
        fp = generate_fingerprint()
        headers = fp.get_default_headers()
        assert "sec-ch-ua" in headers
        assert "sec-ch-ua-full-version-list" in headers
        assert "sec-ch-ua-platform" in headers
        assert "sec-ch-ua-platform-version" in headers
        assert headers["user-agent"] == fp.user_agent

    def test_graphql_headers_include_x_asbd_id(self) -> None:
        fp = generate_fingerprint()
        headers = fp.get_graphql_headers()
        assert headers["x-asbd-id"] == "359341"
        assert headers["origin"] == "https://www.facebook.com"
        assert headers["user-agent"] == fp.user_agent

    def test_default_headers_include_viewport_width(self) -> None:
        fp = generate_fingerprint()
        headers = fp.get_default_headers()
        assert headers["viewport-width"] == str(fp.viewport_width)
        assert "sec-fetch-dest" in headers

    def test_fingerprints_are_randomized(self) -> None:
        """Two fingerprints should differ (high probability)."""
        fp1 = generate_fingerprint()
        fp2 = generate_fingerprint()
        # At least one field should differ between two random fingerprints
        assert (
            fp1.user_agent != fp2.user_agent
            or fp1.sec_ch_ua != fp2.sec_ch_ua
            or fp1.viewport_width != fp2.viewport_width
        )

    def test_graphql_headers_have_content_type(self) -> None:
        fp = generate_fingerprint()
        headers = fp.get_graphql_headers()
        assert headers["content-type"] == "application/x-www-form-urlencoded"
