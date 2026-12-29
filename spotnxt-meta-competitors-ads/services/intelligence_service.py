"""
Intelligence Service: Core engine for competitor ad intelligence.

Implements:
- Ad duration calculation (days_running, start_date, end_date)
- Creative reuse detection and counting
- Advertiser-level aggregation
- High-signal scoring (transparent derived signals, NOT fake performance data)
- Spend/reach estimation (clearly marked as estimates, never as actual Meta data)
- Platform normalization
- Brand-level intelligence profiles
"""

import hashlib
import logging
import re
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple
from collections import Counter, defaultdict

from sqlalchemy import select, func, update, text, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    CompetitorAdStaging,
    CompetitorRAGVector,
    CompetitorAggregateRollup,
    BrandResolution,
    CreativeReuse,
    BrandIntelligence,
)
from brand_config import (
    get_brand_config,
    get_known_page_id,
    validate_page_name,
    SCORING_CONFIG,
    LENDING_NICHE,
    LENDING_BRANDS,
    LENDING_COUNTRY,
    get_canonical_brand_name,
    get_brand_db_keys,
)

logger = logging.getLogger("intelligence_service")


class IntelligenceService:
    """Server-side intelligence engine for competitor ad analysis."""

    # ─────────────────────────────────────────────────
    # PART 3: AD DURATION
    # ─────────────────────────────────────────────────

    @staticmethod
    def calculate_days_running(start_date: Optional[datetime]) -> int:
        """Calculate days running from start_date to now. Dynamic, not hard-coded."""
        if not start_date:
            return 0
        now = datetime.now(timezone.utc)
        if start_date.tzinfo is None:
            start_date = start_date.replace(tzinfo=timezone.utc)
        delta = now - start_date
        return max(0, delta.days)

    @staticmethod
    def parse_start_date(date_str: Optional[str]) -> Optional[datetime]:
        """Parse various Meta start date formats into datetime."""
        if not date_str or date_str == "N/A":
            return None
        formats = [
            "%d %b %Y",       # "15 Jan 2024"
            "%d %B %Y",       # "15 January 2024"
            "%Y-%m-%d",       # "2024-01-15"
            "%Y-%m-%dT%H:%M:%S",  # ISO format
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%d %H:%M:%S",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(date_str.strip(), fmt)
            except ValueError:
                continue
        # Try partial date parsing
        try:
            # Handle "Started running on 15 Jan 2024" style
            match = re.search(r'(\d{1,2})\s+(\w{3})\s+(\d{4})', date_str)
            if match:
                return datetime.strptime(match.group(0), "%d %b %Y")
        except Exception:
            pass
        return None

    @staticmethod
    def update_ad_duration(staging_obj: CompetitorAdStaging, scraped_data: Dict[str, Any]):
        """Update duration fields on a staging object from scraped data."""
        # Parse start_date
        raw_start = scraped_data.get("start_date") or scraped_data.get("started_running_on")
        if raw_start and raw_start != "N/A":
            parsed = IntelligenceService.parse_start_date(raw_start)
            if parsed:
                staging_obj.start_date = parsed
                if not staging_obj.first_seen:
                    staging_obj.first_seen = parsed

        # Calculate days_running dynamically
        if staging_obj.start_date:
            staging_obj.days_running = IntelligenceService.calculate_days_running(staging_obj.start_date)
        elif scraped_data.get("days_running"):
            staging_obj.days_running = int(scraped_data["days_running"])
        elif scraped_data.get("run_days"):
            staging_obj.days_running = int(scraped_data["run_days"])
        else:
            staging_obj.days_running = staging_obj.days_active or 1

        # days_active stays as-is for backward compat
        staging_obj.days_active = staging_obj.days_running or staging_obj.days_active or 1

    # ─────────────────────────────────────────────────
    # PART 4: CREATIVE REUSE
    # ─────────────────────────────────────────────────

    @staticmethod
    def generate_creative_id(media_url: Optional[str], ad_copy: Optional[str] = None) -> str:
        """
        Generate a stable creative identity from the strongest available signal.
        Priority: media URL > content hash.
        """
        if media_url and media_url.startswith("http"):
            # Normalize URL: remove query params, tracking suffixes
            normalized = re.sub(r'[?&](utm_|fbclid|mc_cid|mc_eid).*', '', media_url)
            normalized = re.sub(r'\?.*', '', normalized)  # Remove all query params
            normalized = normalized.rstrip('/')
            return hashlib.sha256(normalized.encode()).hexdigest()[:16]

        if ad_copy:
            # Fallback: content-based hash (less reliable for visual creatives)
            return hashlib.sha256(ad_copy.strip().lower().encode()).hexdigest()[:16]

        return hashlib.sha256(b"unknown_creative").hexdigest()[:16]

    @staticmethod
    def normalize_media_url(url: Optional[str]) -> Optional[str]:
        """Normalize a media URL for comparison (strip tracking params, normalize CDN paths)."""
        if not url:
            return None
        normalized = url.split('?')[0]  # Strip query params
        normalized = normalized.split('#')[0]  # Strip fragments
        normalized = re.sub(r'/s\d+x\d+/', '/', normalized)  # Strip size suffixes
        normalized = re.sub(r'/p\d+x\d+/', '/', normalized)  # Strip pixel suffixes
        normalized = re.sub(r'/c\d+\.\d+\.\d+\.\d+/', '/', normalized)  # Strip IP-like paths
        return normalized.rstrip('/')

    @classmethod
    async def compute_creative_reuse(cls, db: AsyncSession, competitor_id: str):
        """
        Compute creative reuse for all active ads of a competitor.
        Identifies when multiple ads use the same creative asset.
        Updates creative_id and creative_reuse_count on each ad.
        Updates the creative_reuse table.
        """
        # Fetch all active ads for this competitor
        stmt = select(CompetitorAdStaging).where(
            CompetitorAdStaging.competitor_id.ilike(competitor_id),
            CompetitorAdStaging.is_active == True,
        )
        res = await db.execute(stmt)
        ads = res.scalars().all()

        if not ads:
            return {}

        # Group ads by creative_id
        creative_groups: Dict[str, List[CompetitorAdStaging]] = defaultdict(list)

        for ad in ads:
            # Determine creative_id from strongest available signal
            media_url = ad.video_url or ad.image_url or ad.thumbnail_url or ad.creative_asset_reference
            creative_id = cls.generate_creative_id(media_url, ad.ad_copy_text)
            ad.creative_id = creative_id
            creative_groups[creative_id].append(ad)

        # Compute reuse counts and update
        reuse_data = {}
        for creative_id, group_ads in creative_groups.items():
            reuse_count = len(group_ads)
            ad_ids = [a.ad_id for a in group_ads]

            for ad in group_ads:
                ad.creative_reuse_count = reuse_count

            # Upsert creative_reuse table
            cr_stmt = select(CreativeReuse).where(CreativeReuse.creative_id == creative_id)
            cr_res = await db.execute(cr_stmt)
            cr_obj = cr_res.scalar_one_or_none()

            # Determine media info from first ad in group
            first_ad = group_ads[0]
            media_url = first_ad.video_url or first_ad.image_url or first_ad.thumbnail_url
            media_type = first_ad.media_type or first_ad.format

            if not cr_obj:
                cr_obj = CreativeReuse(
                    creative_id=creative_id,
                    competitor_id=competitor_id,
                    media_url=media_url,
                    media_hash=first_ad.media_hash,
                    media_type=media_type,
                    reuse_count=reuse_count,
                    ad_ids=ad_ids,
                    first_seen=first_ad.first_seen,
                    last_seen=first_ad.last_seen,
                    is_high_signal=reuse_count >= SCORING_CONFIG["high_reuse_count"],
                )
                db.add(cr_obj)
            else:
                cr_obj.reuse_count = reuse_count
                cr_obj.ad_ids = ad_ids
                cr_obj.last_seen = datetime.now(timezone.utc)
                cr_obj.is_high_signal = reuse_count >= SCORING_CONFIG["high_reuse_count"]

            reuse_data[creative_id] = {
                "reuse_count": reuse_count,
                "ad_ids": ad_ids,
                "is_high_signal": cr_obj.is_high_signal,
            }

        await db.flush()
        return reuse_data

    # ─────────────────────────────────────────────────
    # PART 5: ADVERTISER SCALE
    # ─────────────────────────────────────────────────

    @classmethod
    async def compute_advertiser_scale(cls, db: AsyncSession, competitor_id: str) -> Dict[str, Any]:
        """
        Compute advertiser-level aggregation for a brand.
        Returns: active_ad_count, unique_creatives, platform_count, avg_days, max_days.
        """
        stmt = select(CompetitorAdStaging).where(
            CompetitorAdStaging.competitor_id.ilike(competitor_id),
            CompetitorAdStaging.is_active == True,
        )
        res = await db.execute(stmt)
        ads = res.scalars().all()

        if not ads:
            return {
                "active_ad_count": 0,
                "unique_creatives": 0,
                "platform_count": 0,
                "platforms_used": [],
                "average_days_running": 0,
                "longest_running_ad_days": 0,
            }

        # Active ad count
        active_count = len(ads)

        # Unique creatives
        creative_ids = set(a.creative_id for a in ads if a.creative_id)
        unique_creatives = len(creative_ids)

        # Platform aggregation
        all_platforms = set()
        for ad in ads:
            if ad.platforms:
                if isinstance(ad.platforms, list):
                    all_platforms.update(ad.platforms)
                elif isinstance(ad.platforms, str):
                    all_platforms.update(p.strip() for p in ad.platforms.split(",") if p.strip())

        # Days running stats
        days_list = [a.days_running or a.days_active or 1 for a in ads]
        avg_days = round(sum(days_list) / len(days_list), 1) if days_list else 0
        max_days = max(days_list) if days_list else 0

        scale = {
            "active_ad_count": active_count,
            "unique_creatives": unique_creatives,
            "platform_count": len(all_platforms),
            "platforms_used": sorted(all_platforms),
            "average_days_running": avg_days,
            "longest_running_ad_days": max_days,
        }

        # Update advertiser_active_ad_count on each ad
        for ad in ads:
            ad.advertiser_active_ad_count = active_count

        await db.flush()
        return scale

    # ─────────────────────────────────────────────────
    # PART 6: PLATFORM SIGNAL
    # ─────────────────────────────────────────────────

    @staticmethod
    def normalize_platforms(raw_platforms: List[str]) -> List[str]:
        """Normalize platform names to consistent values."""
        platform_map = {
            "facebook": "Facebook",
            "fb": "Facebook",
            "instagram": "Instagram",
            "ig": "Instagram",
            "messenger": "Messenger",
            "audience network": "Audience Network",
            "an": "Audience Network",
        }
        normalized = []
        seen = set()
        for p in raw_platforms:
            key = p.lower().strip()
            mapped = platform_map.get(key, p.strip().title())
            if mapped not in seen:
                normalized.append(mapped)
                seen.add(mapped)
        return normalized

    @classmethod
    def update_ad_platforms(cls, staging_obj: CompetitorAdStaging, scraped_data: Dict[str, Any]):
        """Update platform fields on a staging object."""
        raw_platforms = scraped_data.get("platforms", [])
        if isinstance(raw_platforms, str):
            raw_platforms = [p.strip() for p in raw_platforms.split(",") if p.strip()]

        normalized = cls.normalize_platforms(raw_platforms)
        staging_obj.platforms = normalized if normalized else None
        staging_obj.platform_count = len(normalized)

    # ─────────────────────────────────────────────────
    # PART 7: TARGETING DATA
    # ─────────────────────────────────────────────────

    @staticmethod
    def update_ad_targeting(staging_obj: CompetitorAdStaging, scraped_data: Dict[str, Any]):
        """Update targeting fields. Only stores actual Meta data, never fabricated."""
        # Countries
        countries = scraped_data.get("countries")
        if countries:
            if isinstance(countries, str):
                countries = [c.strip() for c in countries.split(",") if c.strip()]
            staging_obj.countries = countries

        # Age targeting
        age_min = scraped_data.get("age_min")
        age_max = scraped_data.get("age_max")
        if age_min is not None:
            staging_obj.age_min = int(age_min)
        if age_max is not None:
            staging_obj.age_max = int(age_max)

        # Gender
        gender = scraped_data.get("gender")
        if gender and gender.lower() in ("all", "men", "women"):
            staging_obj.gender = gender.lower()

    # ─────────────────────────────────────────────────
    # PART 8: SPEND / REACH
    # ─────────────────────────────────────────────────

    @staticmethod
    def update_ad_spend(staging_obj: CompetitorAdStaging, scraped_data: Dict[str, Any]):
        """
        Store spend/reach data. Actual Meta data goes to actual_* fields.
        Estimates go to estimated_* fields. NEVER mix them.
        """
        # Actual Meta-reported data (if available)
        actual_spend = scraped_data.get("actual_spend") or scraped_data.get("spend")
        actual_reach = scraped_data.get("actual_reach") or scraped_data.get("reach")
        actual_impressions = scraped_data.get("actual_impressions") or scraped_data.get("impressions")

        if actual_spend:
            staging_obj.actual_spend = str(actual_spend)
        if actual_reach:
            staging_obj.actual_reach = str(actual_reach)
        if actual_impressions:
            staging_obj.actual_impressions = str(actual_impressions)

    @staticmethod
    def estimate_spend(
        days_running: int,
        min_daily_budget: float = None,
        max_daily_budget: float = None,
    ) -> Dict[str, Any]:
        """
        Estimate spend when actual Meta data is unavailable.
        Returns estimated values with clear method documentation.
        NEVER presents estimates as actual Meta data.
        """
        min_daily = min_daily_budget or SCORING_CONFIG["min_daily_budget_inr"]
        max_daily = max_daily_budget or SCORING_CONFIG["max_daily_budget_inr"]

        estimated_min = min_daily * max(1, days_running)
        estimated_max = max_daily * max(1, days_running)
        estimated_mid = (estimated_min + estimated_max) / 2

        return {
            "estimated_spend": round(estimated_mid, 2),
            "estimated_spend_min": round(estimated_min, 2),
            "estimated_spend_max": round(estimated_max, 2),
            "estimation_method": "daily_budget_range × days_running",
            "estimation_inputs": {
                "min_daily_budget_inr": min_daily,
                "max_daily_budget_inr": max_daily,
                "days_running": days_running,
            },
            "disclaimer": "ESTIMATED — not Meta-reported spend. For directional reference only.",
        }

    # ─────────────────────────────────────────────────
    # PART 9: HIGH-SIGNAL SCORING
    # ─────────────────────────────────────────────────

    @classmethod
    def compute_signal_score(
        cls,
        days_running: int = 0,
        creative_reuse_count: int = 1,
        advertiser_active_ad_count: int = 1,
        platform_count: int = 1,
        has_actual_spend: bool = False,
    ) -> Dict[str, Any]:
        """
        Compute a transparent high-signal score (0-100) based on available signals.
        NOT a 'top performing' claim — just measurable intelligence signals.
        """
        config = SCORING_CONFIG
        score = 0
        reasons = []

        # Duration signal (0-30 points)
        if days_running >= config["very_long_running_days"]:
            score += config["weight_days_running"]
            reasons.append(f"running {days_running} days (very long)")
        elif days_running >= config["long_running_days"]:
            score += int(config["weight_days_running"] * 0.7)
            reasons.append(f"running {days_running} days (long)")
        elif days_running >= 14:
            score += int(config["weight_days_running"] * 0.4)
            reasons.append(f"running {days_running} days")
        elif days_running >= 7:
            score += int(config["weight_days_running"] * 0.2)
            reasons.append(f"running {days_running} days")

        # Creative reuse signal (0-25 points)
        if creative_reuse_count >= config["very_high_reuse_count"]:
            score += config["weight_creative_reuse"]
            reasons.append(f"creative reused {creative_reuse_count} times (very high)")
        elif creative_reuse_count >= config["high_reuse_count"]:
            score += int(config["weight_creative_reuse"] * 0.7)
            reasons.append(f"creative reused {creative_reuse_count} times")
        elif creative_reuse_count >= 2:
            score += int(config["weight_creative_reuse"] * 0.3)
            reasons.append(f"creative reused {creative_reuse_count} times")

        # Advertiser scale signal (0-20 points)
        if advertiser_active_ad_count >= config["very_large_advertiser_count"]:
            score += config["weight_advertiser_scale"]
            reasons.append(f"advertiser has {advertiser_active_ad_count} active ads (very large)")
        elif advertiser_active_ad_count >= config["large_advertiser_count"]:
            score += int(config["weight_advertiser_scale"] * 0.7)
            reasons.append(f"advertiser has {advertiser_active_ad_count} active ads")
        elif advertiser_active_ad_count >= 20:
            score += int(config["weight_advertiser_scale"] * 0.4)
            reasons.append(f"advertiser has {advertiser_active_ad_count} active ads")

        # Platform count signal (0-10 points)
        if platform_count >= 3:
            score += config["weight_platform_count"]
            reasons.append(f"present on {platform_count} platforms")
        elif platform_count >= 2:
            score += int(config["weight_platform_count"] * 0.6)
            reasons.append(f"present on {platform_count} platforms")

        # Actual spend/reach available (0-15 points)
        if has_actual_spend:
            score += config["weight_has_actual_spend"]
            reasons.append("actual Meta spend/reach data available")

        # Cap at 100
        score = min(100, max(0, score))

        return {
            "high_signal_score": score,
            "signal_reasons": reasons,
        }

    @classmethod
    def determine_high_signal_creative(
        cls,
        days_running: int,
        creative_reuse_count: int,
        advertiser_active_ad_count: int,
    ) -> Tuple[bool, List[str]]:
        """
        Determine if a creative qualifies as 'high signal' based on configurable rules.
        NOT 'proven winner' — just measurable signal thresholds.
        """
        config = SCORING_CONFIG
        reasons = []
        is_high_signal = False

        # Rule 1: Long-running AND high creative reuse
        if (days_running >= config["high_signal_min_days"] and
                creative_reuse_count >= config["high_signal_min_reuse"]):
            is_high_signal = True
            reasons.append(f"long-running ({days_running}d) with high reuse ({creative_reuse_count}x)")

        # Rule 2: Long-running AND large advertiser
        if (days_running >= config["high_signal_min_days"] and
                advertiser_active_ad_count >= config["large_advertiser_count"]):
            is_high_signal = True
            reasons.append(f"long-running ({days_running}d) with large advertiser scale ({advertiser_active_ad_count} ads)")

        # Rule 3: Very high creative reuse regardless of duration
        if creative_reuse_count >= config["very_high_reuse_count"]:
            is_high_signal = True
            reasons.append(f"very high creative reuse ({creative_reuse_count}x)")

        return is_high_signal, reasons

    # ─────────────────────────────────────────────────
    # BRAND RESOLUTION
    # ─────────────────────────────────────────────────

    @classmethod
    async def resolve_brand_page(
        cls,
        db: AsyncSession,
        brand_name: str,
        resolved_page_name: Optional[str] = None,
        resolved_page_id: Optional[str] = None,
        resolved_page_url: Optional[str] = None,
        niche: str = "General",
        country_code: str = "ALL",
    ) -> Dict[str, Any]:
        """
        Resolve and validate a brand's Meta page identity.
        Never silently accepts a wrong page match.
        """
        known_config = get_brand_config(brand_name)

        # Use known page ID if available
        known_page_id = known_config.get("page_id", "")
        if known_page_id and not resolved_page_id:
            resolved_page_id = known_page_id
            resolved_page_name = known_config.get("page_name", brand_name)

        # Validate the resolution
        if resolved_page_name:
            validation = validate_page_name(brand_name, resolved_page_name)
        elif resolved_page_id and known_page_id:
            if resolved_page_id == known_page_id:
                validation = {
                    "confidence": 1.0,
                    "reason": f"Page ID matches known ID for '{brand_name}'",
                    "status": "CONFIRMED",
                }
            else:
                validation = {
                    "confidence": 0.2,
                    "reason": f"Resolved page ID '{resolved_page_id}' does not match known ID '{known_page_id}'",
                    "status": "REVIEW",
                }
        else:
            validation = {
                "confidence": 0.3,
                "reason": f"Insufficient data to validate page for '{brand_name}'",
                "status": "REVIEW",
            }

        # Upsert brand resolution record
        br_stmt = select(BrandResolution).where(
            BrandResolution.requested_brand.ilike(brand_name),
            BrandResolution.niche == niche,
        )
        br_res = await db.execute(br_stmt)
        br_obj = br_res.scalar_one_or_none()

        if not br_obj:
            br_obj = BrandResolution(
                requested_brand=brand_name,
                resolved_page_name=resolved_page_name,
                resolved_page_id=resolved_page_id,
                resolved_page_url=resolved_page_url,
                resolution_confidence=validation["confidence"],
                resolution_reason=validation["reason"],
                resolution_status=validation["status"],
                niche=niche,
                country_code=country_code,
                known_page_id=known_page_id or None,
            )
            db.add(br_obj)
        else:
            br_obj.resolved_page_name = resolved_page_name or br_obj.resolved_page_name
            br_obj.resolved_page_id = resolved_page_id or br_obj.resolved_page_id
            br_obj.resolved_page_url = resolved_page_url or br_obj.resolved_page_url
            br_obj.resolution_confidence = validation["confidence"]
            br_obj.resolution_reason = validation["reason"]
            br_obj.resolution_status = validation["status"]

        await db.flush()

        return {
            "requested_brand": brand_name,
            "resolved_page_name": resolved_page_name,
            "resolved_page_id": resolved_page_id,
            "resolution_confidence": validation["confidence"],
            "resolution_status": validation["status"],
            "resolution_reason": validation["reason"],
            "known_page_id": known_page_id,
        }

    # ─────────────────────────────────────────────────
    # ENRICH STAGING AD WITH ALL INTELLIGENCE
    # ─────────────────────────────────────────────────

    @classmethod
    async def enrich_staging_ad(
        cls,
        db: AsyncSession,
        staging_obj: CompetitorAdStaging,
        scraped_data: Dict[str, Any],
        advertiser_scale: Dict[str, Any],
    ):
        """Apply all intelligence fields to a staging ad object."""
        # Duration
        cls.update_ad_duration(staging_obj, scraped_data)

        # Media URLs
        media_url = scraped_data.get("ad_creative_url") or scraped_data.get("permanent_url")
        if media_url and any(ext in str(media_url).lower() for ext in [".mp4", ".webm", "/video/", "video.f"]):
            staging_obj.video_url = media_url
            staging_obj.media_type = "video"
        elif media_url:
            staging_obj.image_url = media_url
            staging_obj.media_type = staging_obj.media_type or "image"

        thumb = scraped_data.get("thumbnail_url")
        if thumb:
            staging_obj.thumbnail_url = thumb

        # Landing URL
        landing = scraped_data.get("landing_page") or scraped_data.get("landing_url")
        if landing:
            staging_obj.landing_url = landing

        # Headline / description
        staging_obj.headline = scraped_data.get("headline") or f"{staging_obj.competitor_id} Active Ad"
        staging_obj.description = scraped_data.get("description") or f"Active for {staging_obj.days_running or staging_obj.days_active or 1} days"

        # Ad library URL
        lib_id = staging_obj.ad_id or scraped_data.get("library_id")
        if lib_id and str(lib_id).isdigit():
            staging_obj.ad_library_url = f"https://www.facebook.com/ads/library/?id={lib_id}"

        # Page info
        staging_obj.page_name = scraped_data.get("page_name") or staging_obj.competitor_id
        staging_obj.page_id = scraped_data.get("page_id")

        # Platforms
        cls.update_ad_platforms(staging_obj, scraped_data)

        # Targeting
        cls.update_ad_targeting(staging_obj, scraped_data)

        # Spend (actual only — never fabricate)
        cls.update_ad_spend(staging_obj, scraped_data)

        # Advertiser scale
        staging_obj.advertiser_active_ad_count = advertiser_scale.get("active_ad_count", 0)

        await db.flush()

        # Creative reuse (needs all ads to be in DB first, computed separately)
        # High-signal scoring (computed after creative reuse)

    # ─────────────────────────────────────────────────
    # POST-PROCESSING: SCORE ALL ADS
    # ─────────────────────────────────────────────────

    @classmethod
    async def score_all_ads(cls, db: AsyncSession, competitor_id: str):
        """Compute signal scores for all active ads after creative reuse is calculated."""
        stmt = select(CompetitorAdStaging).where(
            CompetitorAdStaging.competitor_id.ilike(competitor_id),
            CompetitorAdStaging.is_active == True,
        )
        res = await db.execute(stmt)
        ads = res.scalars().all()

        for ad in ads:
            # Signal score
            score_result = cls.compute_signal_score(
                days_running=ad.days_running or ad.days_active or 0,
                creative_reuse_count=ad.creative_reuse_count or 1,
                advertiser_active_ad_count=ad.advertiser_active_ad_count or 1,
                platform_count=ad.platform_count or 0,
                has_actual_spend=bool(ad.actual_spend),
            )
            ad.high_signal_score = score_result["high_signal_score"]
            ad.signal_reasons = score_result["signal_reasons"]

            # High-signal creative determination
            is_high, high_reasons = cls.determine_high_signal_creative(
                days_running=ad.days_running or ad.days_active or 0,
                creative_reuse_count=ad.creative_reuse_count or 1,
                advertiser_active_ad_count=ad.advertiser_active_ad_count or 1,
            )
            ad.high_signal_creative = is_high

            # Estimated spend (clearly marked)
            if not ad.actual_spend:
                est = cls.estimate_spend(ad.days_running or ad.days_active or 1)
                ad.estimated_spend = est["estimated_spend"]
                ad.estimation_method = est["estimation_method"]
                ad.estimation_inputs = est["estimation_inputs"]

        await db.flush()

    # ─────────────────────────────────────────────────
    # BRAND INTELLIGENCE PROFILE
    # ─────────────────────────────────────────────────

    @classmethod
    async def get_brand_intelligence(cls, db: AsyncSession, brand_name: str) -> Dict[str, Any]:
        """Get aggregated intelligence profile for a brand."""
        db_keys = get_brand_db_keys(brand_name)
        
        # Get brand resolution
        br_conds = [BrandResolution.requested_brand.ilike(k) for k in db_keys]
        br_stmt = select(BrandResolution).where(or_(*br_conds))
        br_res = await db.execute(br_stmt)
        resolution = br_res.scalar_one_or_none()

        # Get all active ads
        key_conds = [CompetitorAdStaging.competitor_id.ilike(k) for k in db_keys]
        stmt = select(CompetitorAdStaging).where(
            or_(*key_conds),
            CompetitorAdStaging.is_active == True,
        )
        res = await db.execute(stmt)
        ads = res.scalars().all()

        if not ads:
            return {
                "brand": brand_name,
                "status": "no_data",
                "message": f"No active ads found for '{brand_name}'",
            }

        # Aggregate stats
        days_list = [a.days_running or a.days_active or 1 for a in ads]
        creative_ids = set(a.creative_id for a in ads if a.creative_id)

        all_platforms = set()
        for ad in ads:
            if ad.platforms and isinstance(ad.platforms, list):
                all_platforms.update(ad.platforms)

        all_countries = set()
        for ad in ads:
            if ad.countries and isinstance(ad.countries, list):
                all_countries.update(ad.countries)

        # Top creative (highest reuse)
        top_creative = None
        creative_reuse_map = defaultdict(list)
        for ad in ads:
            if ad.creative_id:
                creative_reuse_map[ad.creative_id].append(ad)

        if creative_reuse_map:
            top_cid = max(creative_reuse_map.keys(), key=lambda k: len(creative_reuse_map[k]))
            top_ads = creative_reuse_map[top_cid]
            top_creative = {
                "creative_id": top_cid,
                "reuse_count": len(top_ads),
                "days_running": max(a.days_running or a.days_active or 1 for a in top_ads),
                "signal_score": max((a.high_signal_score or 0) for a in top_ads),
                "media_url": top_ads[0].video_url or top_ads[0].image_url,
            }

        # High-signal creatives
        high_signal_count = sum(1 for a in ads if a.high_signal_creative)

        return {
            "brand": brand_name,
            "resolution": {
                "page_name": resolution.resolved_page_name if resolution else None,
                "page_id": resolution.resolved_page_id if resolution else None,
                "status": resolution.resolution_status if resolution else "UNKNOWN",
                "confidence": resolution.resolution_confidence if resolution else 0.0,
            } if resolution else None,
            "active_ads": len(ads),
            "unique_creatives": len(creative_ids),
            "high_signal_creatives": high_signal_count,
            "platforms": sorted(all_platforms),
            "platform_count": len(all_platforms),
            "average_days_running": round(sum(days_list) / len(days_list), 1),
            "longest_running_ad_days": max(days_list),
            "available_targeting": {
                "countries": sorted(all_countries) if all_countries else [],
                "age_ranges": [
                    {"min": a.age_min, "max": a.age_max}
                    for a in ads if a.age_min or a.age_max
                ],
            },
            "actual_spend_available": any(a.actual_spend for a in ads),
            "top_creative": top_creative,
        }

    # ─────────────────────────────────────────────────
    # TOP / HIGH-SIGNAL ADS
    # ─────────────────────────────────────────────────

    @classmethod
    async def get_top_ads(cls, db: AsyncSession, brand_name: str, limit: int = 20) -> List[Dict[str, Any]]:
        """Get top/high-signal ads for a brand, sorted by signal_score descending."""
        db_keys = get_brand_db_keys(brand_name)
        key_conds = [CompetitorAdStaging.competitor_id.ilike(k) for k in db_keys]
        stmt = (
            select(CompetitorAdStaging)
            .where(
                or_(*key_conds),
                CompetitorAdStaging.is_active == True,
            )
            .order_by(CompetitorAdStaging.high_signal_score.desc().nullslast())
            .limit(limit)
        )
        res = await db.execute(stmt)
        ads = res.scalars().all()

        return [
            {
                "ad_id": ad.ad_id,
                "page_name": ad.page_name,
                "primary_text": ad.ad_copy_text,
                "headline": ad.headline,
                "cta": ad.cta_type,
                "landing_url": ad.landing_url,
                "media_type": ad.media_type,
                "image_url": ad.image_url,
                "video_url": ad.video_url,
                "start_date": ad.start_date.isoformat() if ad.start_date else None,
                "days_running": ad.days_running or ad.days_active,
                "platforms": ad.platforms,
                "creative_id": ad.creative_id,
                "creative_reuse_count": ad.creative_reuse_count,
                "high_signal_score": ad.high_signal_score,
                "signal_reasons": ad.signal_reasons,
                "high_signal_creative": ad.high_signal_creative,
                "actual_spend": ad.actual_spend,
                "estimated_spend": ad.estimated_spend,
                "ad_library_url": ad.ad_library_url,
            }                    for ad in ads
                ]

    # ─────────────────────────────────────────────────
    # BRAND-LEVEL INTELLIGENCE SUMMARY (brand_intelligence table)
    # Idempotent per-brand rollup: total ads, estimated spend (never actual),
    # and top/high-signal ads ranked by derived high_signal_score.
    # ─────────────────────────────────────────────────

    @staticmethod
    def is_ad_currently_active(ad: CompetitorAdStaging, now: Optional[datetime] = None) -> bool:
        """
        Determine whether an ad is CURRENTLY RUNNING on Meta from available
        source data. This is NOT simply `is_active` or COUNT(*):

        1. If the ad has an end_date and that date has passed -> NOT active
           (authoritative: the ad stopped running regardless of any flag).
        2. If it has no end_date and the source currently lists it as active
           -> active.
        """
        if now is None:
            now = datetime.now(timezone.utc)

        end = ad.end_date
        if end is not None:
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            if end < now:
                return False

        return bool(ad.is_active)

    @staticmethod
    def _serialize_top_ad(rank: int, ad: CompetitorAdStaging) -> Dict[str, Any]:
        """Serialize one top/high-signal ad snapshot for brand_intelligence.top_ads."""
        return {
            "rank": rank,
            "ad_id": ad.ad_id,
            "creative_id": ad.creative_id,
            "page_name": ad.page_name,
            "headline": ad.headline,
            "primary_text": (ad.ad_copy_text or "")[:300] or None,
            "cta_type": ad.cta_type,
            "landing_url": ad.landing_url,
            "media_type": ad.media_type,
            "image_url": ad.image_url,
            "video_url": ad.video_url,
            "start_date": ad.start_date.isoformat() if ad.start_date else None,
            "days_running": ad.days_running or ad.days_active or 1,
            "platforms": ad.platforms if isinstance(ad.platforms, list) else None,
            "creative_reuse_count": ad.creative_reuse_count or 1,
            "high_signal_score": ad.high_signal_score or 0,
            "high_signal_creative": bool(ad.high_signal_creative),
            "estimated_spend": ad.estimated_spend,
            "actual_spend": ad.actual_spend,  # Meta-reported range string; kept separate, never summed into estimates
            "ad_library_url": ad.ad_library_url,
            "signal_note": (
                "Ranked by derived high_signal_score (duration, creative reuse, "
                "advertiser scale, platform breadth) — NOT Meta-reported performance data."
            ),
        }

    @staticmethod
    def _serialize_brand_summary(row: BrandIntelligence) -> Dict[str, Any]:
        """Serialize a BrandIntelligence row into the API-facing dict shape."""
        return {
            "brand": row.brand,
            "niche": row.niche,
            "country_code": row.country_code,
            "total_collected_ads": row.total_collected_ads or 0,
            "active_ads": row.active_ads or 0,
            "inactive_ads": row.inactive_ads or 0,
            "unique_creatives": row.unique_creatives or 0,
            "estimated_total_spend": row.estimated_total_spend,
            "estimated_spend_ads_counted": row.estimated_spend_ads_counted or 0,
            "actual_spend_ads_count": row.actual_spend_ads_count or 0,
            "actual_spend_available": bool(row.actual_spend_available),
            "avg_days_running": row.avg_days_running,
            "max_days_running": row.max_days_running,
            "avg_high_signal_score": row.avg_high_signal_score,
            "max_high_signal_score": row.max_high_signal_score,
            "high_signal_ads_count": row.high_signal_ads_count or 0,
            "top_ads_count": row.top_ads_count or 0,
            "top_ads": row.top_ads or [],
            "platforms": row.platforms or [],
            "last_collection_at": row.last_collection_at.isoformat() if row.last_collection_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @classmethod
    async def refresh_brand_summary(
        cls,
        db: AsyncSession,
        brand_name: str,
        niche: Optional[str] = None,
        country_code: Optional[str] = None,
        top_ads_limit: int = 10,
    ) -> Dict[str, Any]:
        """
        Recompute and idempotently upsert the brand-level intelligence summary.
        Safe to run repeatedly: existing rows are updated in place, never duplicated.

        - total_collected_ads: every staging row for the brand (active + inactive)
        - active_ads: ads the source confirms are CURRENTLY RUNNING — an ad with
          an end_date that has passed is NOT active, even if still flagged active.
        - inactive_ads: collected but not currently running.
        - estimated_total_spend: SUM of per-ad estimated_spend ONLY.
          actual_spend (Meta-reported range strings) is tracked separately via
          actual_spend_ads_count / actual_spend_available and is NEVER merged in.
        - top_ads: top ads ranked by derived high_signal_score (duration, reuse,
          advertiser scale, platform breadth) — NOT Meta "top performing" data.

        Resolves legacy competitor_id aliases (e.g. 'increed' -> 'InCred') so
        summaries include ads stored under older collection keys.
        """
        brand = get_canonical_brand_name(brand_name)
        db_keys = get_brand_db_keys(brand_name)
        key_conds = [CompetitorAdStaging.competitor_id.ilike(k) for k in db_keys]

        # Total ads collected (all rows, active or not)
        total_stmt = select(func.count()).select_from(CompetitorAdStaging).where(or_(*key_conds))
        total_collected_ads = (await db.execute(total_stmt)).scalar() or 0

        # Fetch ALL rows once; active/inactive is determined per-ad below —
        # active_ads is NOT COUNT(*) and NOT simply the is_active flag.
        ads_res = await db.execute(
            select(CompetitorAdStaging).where(or_(*key_conds))
        )
        all_rows = ads_res.scalars().all()

        now = datetime.now(timezone.utc)

        # Currently-running determination per ad (source end_date/status aware)
        ads = [a for a in all_rows if cls.is_ad_currently_active(a, now)]
        active_ads = len(ads)
        inactive_ads = total_collected_ads - active_ads

        if ads:
            unique_creatives = len({a.creative_id for a in ads if a.creative_id})

            # Estimated spend aggregation — estimates only, never actual spend
            estimated_values = [float(a.estimated_spend) for a in ads if a.estimated_spend is not None]
            estimated_total_spend = round(sum(estimated_values), 2)
            estimated_spend_ads_counted = len(estimated_values)

            actual_spend_ads_count = sum(1 for a in ads if a.actual_spend)
            actual_spend_available = actual_spend_ads_count > 0

            days_list = [a.days_running or a.days_active or 1 for a in ads]
            avg_days_running = round(sum(days_list) / len(days_list), 1)
            max_days_running = max(days_list)

            scores = [a.high_signal_score for a in ads if a.high_signal_score is not None]
            avg_high_signal_score = round(sum(scores) / len(scores), 1) if scores else None
            max_high_signal_score = max(scores) if scores else None
            high_signal_ads_count = sum(1 for a in ads if a.high_signal_creative)

            platform_set = set()
            for a in ads:
                if a.platforms and isinstance(a.platforms, list):
                    platform_set.update(a.platforms)
            platforms = sorted(platform_set)

            # Top ads by derived high_signal_score (tie-break: longer running first)
            ranked = sorted(
                ads,
                key=lambda a: (a.high_signal_score or 0, a.days_running or a.days_active or 0),
                reverse=True,
            )
            top_ads = [cls._serialize_top_ad(rank=i, ad=ad) for i, ad in enumerate(ranked[:top_ads_limit], start=1)]
        else:
            # Zero-ads brand: row is still written so zero-coverage is explicit.
            # Averages are None (not calculable); sums over an empty set are 0.
            unique_creatives = 0
            estimated_total_spend = 0.0
            estimated_spend_ads_counted = 0
            actual_spend_ads_count = 0
            actual_spend_available = False
            avg_days_running = None
            max_days_running = None
            avg_high_signal_score = None
            max_high_signal_score = None
            high_signal_ads_count = 0
            platforms = []
            top_ads = []
            inactive_ads = total_collected_ads

        # Idempotent upsert on canonical brand name; adopt/merge legacy alias rows
        row_res = await db.execute(select(BrandIntelligence).where(BrandIntelligence.brand == brand))
        summary = row_res.scalar_one_or_none()
        if summary is None:
            alias_conds = [BrandIntelligence.brand == k for k in db_keys if k != brand.lower()]
            if alias_conds:
                alias_res = await db.execute(select(BrandIntelligence).where(or_(*alias_conds)))
                alias_rows = alias_res.scalars().all()
                if alias_rows:
                    summary = alias_rows[0]
                    summary.brand = brand
                    for extra in alias_rows[1:]:
                        await db.delete(extra)

        if summary is None:
            summary = BrandIntelligence(
                brand=brand,
                niche=niche or "General",
                country_code=country_code or "ALL",
            )
            db.add(summary)

        if niche:
            summary.niche = niche
        if country_code:
            summary.country_code = country_code

        summary.total_collected_ads = total_collected_ads
        summary.active_ads = active_ads
        summary.inactive_ads = inactive_ads
        summary.unique_creatives = unique_creatives
        summary.estimated_total_spend = estimated_total_spend
        summary.estimated_spend_ads_counted = estimated_spend_ads_counted
        summary.actual_spend_ads_count = actual_spend_ads_count
        summary.actual_spend_available = actual_spend_available
        summary.avg_days_running = avg_days_running
        summary.max_days_running = max_days_running
        summary.avg_high_signal_score = avg_high_signal_score
        summary.max_high_signal_score = max_high_signal_score
        summary.high_signal_ads_count = high_signal_ads_count
        summary.top_ads_count = len(top_ads)
        summary.top_ads = top_ads
        summary.platforms = platforms
        summary.last_collection_at = now

        await db.flush()
        # flush() expires server-generated columns (created_at/updated_at);
        # explicitly reload so serialization doesn't trigger sync lazy-loads.
        await db.refresh(summary)
        return cls._serialize_brand_summary(summary)

    @classmethod
    async def refresh_all_brand_summaries(
        cls,
        db: AsyncSession,
        brands: Optional[List[str]] = None,
        niche: Optional[str] = LENDING_NICHE,
        country_code: Optional[str] = LENDING_COUNTRY,
    ) -> List[Dict[str, Any]]:
        """Refresh summaries for all lending brands (or an explicit list). Idempotent."""
        if brands is not None:
            brand_names = brands
        else:
            stmt = select(CompetitorAdStaging.competitor_id).distinct()
            res = await db.execute(stmt)
            staging_brands = res.scalars().all()
            
            brand_set = set(LENDING_BRANDS)
            for b in staging_brands:
                if b:
                    brand_set.add(get_canonical_brand_name(b))
            brand_names = sorted(list(brand_set))
        summaries = []
        for brand_name in brand_names:
            try:
                summaries.append(
                    await cls.refresh_brand_summary(db, brand_name, niche=niche, country_code=country_code)
                )
            except Exception as e:
                logger.error(f"[INTELLIGENCE] Failed to refresh summary for '{brand_name}': {e}", exc_info=True)
                summaries.append({"brand": brand_name, "status": "error", "error": str(e)})
        return summaries

    @classmethod
    async def get_all_brand_summaries(cls, db: AsyncSession, niche: Optional[str] = None, active_only: bool = False) -> List[Dict[str, Any]]:
        """Return stored brand-level summaries ordered by active ad volume."""
        stmt = select(BrandIntelligence)
        if niche:
            stmt = stmt.where(BrandIntelligence.niche == niche)
        if active_only:
            stmt = stmt.where(BrandIntelligence.active_ads > 0)
        stmt = stmt.order_by(BrandIntelligence.active_ads.desc(), BrandIntelligence.brand.asc())
        res = await db.execute(stmt)
        rows = res.scalars().all()
        return [cls._serialize_brand_summary(r) for r in rows]

    @classmethod
    async def get_brand_summary(cls, db: AsyncSession, brand_name: str) -> Optional[Dict[str, Any]]:
        """Return the stored summary for one brand (alias/case-insensitive lookup), or None."""
        brand = get_canonical_brand_name(brand_name)
        lookup_names = {brand.lower(), *get_brand_db_keys(brand_name)}
        stmt = select(BrandIntelligence).where(
            or_(*[BrandIntelligence.brand.ilike(n) for n in lookup_names])
        )
        res = await db.execute(stmt)
        row = res.scalars().first()
        return cls._serialize_brand_summary(row) if row else None

    @classmethod
    async def get_brand_summary_top_ads(cls, db: AsyncSession, brand_name: str) -> Optional[List[Dict[str, Any]]]:
        """Return the stored top/high-signal ad snapshot for a brand, or None if no summary exists."""
        summary = await cls.get_brand_summary(db, brand_name)
        if summary is None:
            return None
        return summary.get("top_ads") or []

    # ─────────────────────────────────────────────────
    # CREATIVE ANALYSIS
    # ─────────────────────────────────────────────────

    @classmethod
    async def get_creative_analysis(cls, db: AsyncSession, brand_name: str) -> List[Dict[str, Any]]:
        """Get creative reuse analysis for a brand, sorted by reuse count."""
        stmt = select(CreativeReuse).where(
            CreativeReuse.competitor_id.ilike(brand_name),
            CreativeReuse.reuse_count > 1,
        ).order_by(CreativeReuse.reuse_count.desc())
        res = await db.execute(stmt)
        creatives = res.scalars().all()

        return [
            {
                "creative_id": cr.creative_id,
                "reuse_count": cr.reuse_count,
                "ad_ids": cr.ad_ids,
                "media_type": cr.media_type,
                "media_url": cr.media_url,
                "is_high_signal": cr.is_high_signal,
                "first_seen": cr.first_seen.isoformat() if cr.first_seen else None,
                "last_seen": cr.last_seen.isoformat() if cr.last_seen else None,
            }
            for cr in creatives
        ]

    # ─────────────────────────────────────────────────
    # CSV EXPORT
    # ─────────────────────────────────────────────────

    @classmethod
    async def export_brand_ads_csv(cls, db: AsyncSession, brand_name: str) -> List[Dict[str, Any]]:
        """Export all active ads for a brand in a flat, CSV-ready format."""
        stmt = (
            select(CompetitorAdStaging)
            .where(
                CompetitorAdStaging.competitor_id.ilike(brand_name),
                CompetitorAdStaging.is_active == True,
            )
            .order_by(CompetitorAdStaging.high_signal_score.desc().nullslast())
        )
        res = await db.execute(stmt)
        ads = res.scalars().all()

        return [
            {
                "brand": ad.competitor_id,
                "page_name": ad.page_name,
                "page_id": ad.page_id,
                "meta_ad_id": ad.ad_id,
                "ad_library_url": ad.ad_library_url,
                "primary_text": ad.ad_copy_text,
                "headline": ad.headline,
                "description": ad.description,
                "cta": ad.cta_type,
                "landing_url": ad.landing_url,
                "start_date": ad.start_date.isoformat() if ad.start_date else None,
                "days_running": ad.days_running or ad.days_active,
                "platforms": ",".join(ad.platforms) if ad.platforms and isinstance(ad.platforms, list) else "",
                "platform_count": ad.platform_count,
                "creative_id": ad.creative_id,
                "creative_reuse_count": ad.creative_reuse_count,
                "advertiser_active_ad_count": ad.advertiser_active_ad_count,
                "actual_spend": ad.actual_spend or "",
                "actual_reach": ad.actual_reach or "",
                "estimated_spend": ad.estimated_spend or "",
                "estimated_reach": ad.estimated_reach or "",
                "estimation_method": ad.estimation_method or "",
                "high_signal_score": ad.high_signal_score,
                "signal_reasons": "; ".join(ad.signal_reasons) if ad.signal_reasons else "",
            }
            for ad in ads
        ]
