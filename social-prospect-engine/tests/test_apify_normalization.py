"""
Tests for Apify X scraper normalization layer.
Covers: current schema, twitterId present/missing, error objects, mixed items,
and end-to-end ingestion → analysis → COMPLETED flow.
"""
import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from sqlmodel import Session, select, SQLModel
from fastapi.testclient import TestClient

from core.database import engine
from scrapers.apify_provider import ApifyXScraper
from scrapers.base import NormalizedPost, NormalizedProfile
from scrapers.exceptions import ScraperError
from core.ingestion import IngestionService
from core.workflow import WorkflowOrchestrator
from ai.schemas import AIAnalysisResult
from models.prospect import SearchJob, Post, SocialProfile, ProspectAnalysis


def setup_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)


def _make_scraper():
    """Create an ApifyXScraper without hitting __init__ (avoids needing real API token)."""
    return ApifyXScraper.__new__(ApifyXScraper)


# ============================================================
# 1. CURRENT APIFY SCHEMA — author with twitterId
# ============================================================

class TestCurrentApifySchemaWithTwitterId:
    def test_maps_correctly(self):
        scraper = _make_scraper()
        raw = {
            "type": "tweet",
            "tweetId": "2090105778414010845",
            "fullText": "Meta ads ROAS is declining fast for my ecom brand",
            "url": "https://x.com/pengennyetir/status/2090105778414010845",
            "createdAt": "2026-08-19T10:00:00.000Z",
            "likeCount": 15,
            "replyCount": 3,
            "retweetCount": 2,
            "viewCount": 500,
            "author": {
                "userName": "pengennyetir",
                "twitterId": "123456789",
                "name": "Test User",
                "followers": 5000,
                "following": 200,
            },
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.platform_post_id == "2090105778414010845"
        assert result.author.username == "pengennyetir"
        assert result.author.platform_user_id == "123456789"
        assert result.text == "Meta ads ROAS is declining fast for my ecom brand"
        assert result.likes == 15
        assert result.views == 500

    def test_full_text_preferred(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "999",
            "text": "Short",
            "fullText": "This is the full text with complete tweet content about Meta ads",
            "author": {"userName": "ft_user", "twitterId": "uid_ft", "name": "FT", "followers": 100},
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.text == "This is the full text with complete tweet content about Meta ads"


# ============================================================
# 2. author.twitterId MISSING — userName fallback
# ============================================================

class TestTwitterIdMissingUsernameFallback:
    def test_empty_twitterId_uses_username(self):
        scraper = _make_scraper()
        raw = {
            "type": "tweet",
            "tweetId": "2090058805287469135",
            "fullText": "Creative fatigue killing our ROAS",
            "url": "https://x.com/nickmarketeer/status/2090058805287469135",
            "author": {
                "userName": "nickmarketeer",
                "twitterId": "",
                "name": "Nick Marketer",
                "followers": 3000,
            },
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.author.username == "nickmarketeer"
        assert result.author.platform_user_id == "username_nickmarketeer"

    def test_none_twitterId_uses_username(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "111",
            "fullText": "CPA is rising across all campaigns",
            "author": {
                "userName": "cpa_guy",
                "twitterId": None,
                "name": "CPA",
                "followers": 500,
            },
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.author.platform_user_id == "username_cpa_guy"

    def test_zero_twitterId_uses_username(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "222",
            "fullText": "Scaling Meta ads is hard",
            "author": {
                "userName": "scale_user",
                "twitterId": 0,
                "name": "Scale",
                "followers": 100,
            },
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.author.platform_user_id == "username_scale_user"

    def test_no_twitterId_key_uses_id_fallback(self):
        """When twitterId key doesn't exist at all, falls back to 'id' key."""
        scraper = _make_scraper()
        raw = {
            "tweetId": "333",
            "fullText": "Testing id field fallback",
            "author": {
                "userName": "id_fallback_user",
                "id": "numeric_id_999",
                "name": "Fallback",
                "followers": 200,
            },
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.author.platform_user_id == "numeric_id_999"

    def test_no_id_no_twitterId_uses_username(self):
        """When neither twitterId nor id exist, uses username."""
        scraper = _make_scraper()
        raw = {
            "tweetId": "444",
            "fullText": "No ID at all",
            "author": {
                "userName": "no_id_user",
                "name": "No ID",
                "followers": 50,
            },
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.author.platform_user_id == "username_no_id_user"


# ============================================================
# 3. MISSING tweetId — rejected
# ============================================================

class TestMissingTweetId:
    def test_no_tweetId_rejected(self):
        scraper = _make_scraper()
        raw = {
            "type": "tweet",
            "text": "Some text about Meta ads",
            "author": {"userName": "user1", "twitterId": "123"},
        }
        assert scraper._map_post(raw) is None

    def test_empty_tweetId_rejected(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "",
            "text": "Some text",
            "author": {"userName": "user1", "twitterId": "123"},
        }
        assert scraper._map_post(raw) is None

    def test_zero_tweetId_rejected(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": 0,
            "text": "Some text",
            "author": {"userName": "user1", "twitterId": "123"},
        }
        assert scraper._map_post(raw) is None


# ============================================================
# 4. APIFY ERROR OBJECTS — rejected gracefully
# ============================================================

class TestApifyErrorObjects:
    def test_error_type_field(self):
        scraper = _make_scraper()
        raw = {
            "type": "error",
            "error": "Invalid JSON from GraphQL API",
            "message": "Search failed",
        }
        assert scraper._map_post(raw) is None

    def test_error_without_type(self):
        """Error objects that have error/message but no 'type' field."""
        scraper = _make_scraper()
        raw = {
            "error": "GraphQL rate limit exceeded",
            "message": "Too many requests",
        }
        assert scraper._map_post(raw) is None

    def test_status_code_error(self):
        scraper = _make_scraper()
        raw = {
            "statusCode": 429,
            "message": "Rate limited",
        }
        assert scraper._map_post(raw) is None

    def test_unknown_type_with_error(self):
        """Unknown type + error field = error object."""
        scraper = _make_scraper()
        raw = {
            "type": "unknown",
            "error": "Something went wrong",
        }
        assert scraper._map_post(raw) is None


# ============================================================
# 5. MISSING AUTHOR — rejected with URL fallback
# ============================================================

class TestMissingAuthor:
    def test_no_author_no_url_rejected(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "555",
            "fullText": "Some text about Meta ads",
            # No author, no url
        }
        assert scraper._map_post(raw) is None

    def test_no_author_with_url_fallback(self):
        """When no author dict exists, extract username from tweet URL."""
        scraper = _make_scraper()
        raw = {
            "tweetId": "666",
            "fullText": "Extracting username from URL",
            "url": "https://x.com/url_extracted_user/status/666",
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.author.username == "url_extracted_user"
        assert result.author.platform_user_id == "username_url_extracted_user"

    def test_empty_author_dict_rejected(self):
        """Empty author dict {} should be treated as no author."""
        scraper = _make_scraper()
        raw = {
            "tweetId": "777",
            "fullText": "Post with empty author",
            "author": {},
        }
        assert scraper._map_post(raw) is None

    def test_author_with_empty_username_rejected(self):
        """Author dict present but userName is empty string."""
        scraper = _make_scraper()
        raw = {
            "tweetId": "888",
            "fullText": "Post with empty username in author",
            "author": {"userName": "", "twitterId": "123", "name": "No User"},
        }
        assert scraper._map_post(raw) is None

    def test_user_key_path(self):
        """Author data under 'user' key instead of 'author'."""
        scraper = _make_scraper()
        raw = {
            "tweetId": "999",
            "fullText": "Testing user key path",
            "user": {
                "userName": "user_key_user",
                "twitterId": "uid_user_key",
                "name": "User Key",
                "followers": 300,
            },
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.author.username == "user_key_user"


# ============================================================
# 6. MIXED VALID TWEETS + ERROR OBJECTS
# ============================================================

class TestMixedValidAndErrorObjects:
    def test_filters_errors_normalizes_valid(self):
        scraper = _make_scraper()
        items = [
            {
                "type": "tweet",
                "tweetId": "111",
                "fullText": "Valid tweet about Meta ads",
                "author": {"userName": "valid_user", "twitterId": "uid1", "name": "Valid", "followers": 100},
            },
            {
                "type": "error",
                "error": "GraphQL error",
                "message": "Failed",
            },
            {
                "tweetId": "222",
                "fullText": "Another valid tweet about ROAS",
                "error": "This has an error key but also has tweetId",
                "author": {"userName": "has_error_key", "twitterId": "uid2", "name": "Both", "followers": 200},
            },
            {
                "error": "No tweetId here",
                "message": "Just an error",
            },
            {
                "type": "tweet",
                "tweetId": "333",
                "fullText": "Tweet with empty twitterId",
                "author": {"userName": "no_id_user", "twitterId": "", "name": "No ID", "followers": 50},
            },
        ]

        normalized = [scraper._map_post(item) for item in items]
        valid = [p for p in normalized if p is not None]

        # Item 0: valid, Item 1: error, Item 2: has tweetId so treated as valid,
        #         Item 3: error (no tweetId), Item 4: valid (username fallback)
        assert len(valid) == 3
        assert valid[0].author.username == "valid_user"
        assert valid[1].author.username == "has_error_key"
        assert valid[2].author.platform_user_id == "username_no_id_user"

    def test_all_errors_returns_empty(self):
        scraper = _make_scraper()
        items = [
            {"type": "error", "error": "err1"},
            {"error": "err2", "message": "fail"},
            {"statusCode": 500},
        ]
        normalized = [scraper._map_post(item) for item in items]
        valid = [p for p in normalized if p is not None]
        assert len(valid) == 0

    def test_all_valid_returns_all(self):
        scraper = _make_scraper()
        items = [
            {
                "tweetId": f"{1000 + i}",
                "fullText": f"Valid post {i} about Meta ads and ROAS",
                "author": {"userName": f"user_{i}", "twitterId": f"uid_{i}", "name": f"User {i}", "followers": i * 100},
            }
            for i in range(5)
        ]
        normalized = [scraper._map_post(item) for item in items]
        valid = [p for p in normalized if p is not None]
        assert len(valid) == 5


# ============================================================
# 7. SHORT/EMPTY TEXT — rejected
# ============================================================

class TestTextValidation:
    def test_empty_text_rejected(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "100",
            "fullText": "",
            "author": {"userName": "u", "twitterId": "1"},
        }
        assert scraper._map_post(raw) is None

    def test_short_text_rejected(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "101",
            "fullText": "Hi",
            "author": {"userName": "u", "twitterId": "1"},
        }
        assert scraper._map_post(raw) is None

    def test_exactly_5_chars_accepted(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "102",
            "fullText": "Hello",
            "author": {"userName": "u", "twitterId": "1"},
        }
        result = scraper._map_post(raw)
        assert result is not None


# ============================================================
# 8. METRICS AS STRINGS — safe int conversion
# ============================================================

class TestSafeIntConversion:
    def test_string_metrics(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "200",
            "fullText": "Testing string metric values for Meta ads",
            "author": {"userName": "metrics_user", "twitterId": "uid_m"},
            "likeCount": "42",
            "replyCount": "7",
            "retweetCount": "3",
            "viewCount": "1500",
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.likes == 42
        assert result.replies == 7
        assert result.reposts == 3
        assert result.views == 1500

    def test_none_metrics_default_to_zero(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "201",
            "fullText": "Testing None metric values",
            "author": {"userName": "none_user", "twitterId": "uid_n"},
            "likeCount": None,
            "replyCount": None,
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.likes == 0
        assert result.replies == 0


# ============================================================
# 9. USER NAME NORMALIZATION — @ prefix stripped
# ============================================================

class TestUsernameNormalization:
    def test_at_prefix_stripped(self):
        scraper = _make_scraper()
        raw = {
            "tweetId": "300",
            "fullText": "Testing @ prefix stripping in username",
            "author": {"userName": "@has_at_prefix", "twitterId": "uid_at"},
        }
        result = scraper._map_post(raw)
        assert result is not None
        assert result.author.username == "has_at_prefix"


# ============================================================
# 10. SEARCH_POSTS METHOD — end-to-end normalization
# ============================================================

class TestSearchPostsNormalization:
    """Tests the full search_posts loop with mock items."""

    def test_mixed_items_normalizes_only_valid(self):
        """Simulates Apify returning mix of valid tweets and error objects."""
        scraper = _make_scraper()

        items = [
            {
                "type": "tweet", "tweetId": "s1",
                "fullText": "Meta ads ROAS declining", "likeCount": 10,
                "author": {"userName": "user_s1", "twitterId": "uid_s1", "name": "S1", "followers": 500},
            },
            {"type": "error", "error": "GraphQL failure"},
            {
                "type": "tweet", "tweetId": "s2",
                "fullText": "CPA increasing on Facebook", "viewCount": "200",
                "author": {"userName": "user_s2", "twitterId": "", "name": "S2", "followers": 300},
            },
            {
                "tweetId": "s3",
                "fullText": "Just a short text",
                "author": {"userName": "user_s3", "twitterId": "uid_s3", "name": "S3", "followers": 100},
            },
        ]

        # Mock the ApifyClient
        mock_run = MagicMock()
        mock_run.default_dataset_id = "dataset_123"

        mock_actor = MagicMock()
        mock_actor.call.return_value = mock_run

        mock_client = MagicMock()
        mock_client.actor.return_value = mock_actor
        mock_client.dataset.return_value.list_items.return_value = MagicMock(items=items)

        scraper.client = mock_client
        scraper.actor_id = "test/actor"

        result = scraper.search_posts("test query", limit=10)
        assert len(result) == 3
        usernames = {p.author.username for p in result}
        assert usernames == {"user_s1", "user_s2", "user_s3"}

    def test_all_errors_returns_empty_list(self):
        """When Apify returns only error objects, normalization returns empty."""
        scraper = _make_scraper()

        items = [
            {"type": "error", "error": "fail1"},
            {"error": "fail2", "message": "also fail"},
        ]

        mock_run = MagicMock()
        mock_run.default_dataset_id = "dataset_456"
        mock_actor = MagicMock()
        mock_actor.call.return_value = mock_run
        mock_client = MagicMock()
        mock_client.actor.return_value = mock_actor
        mock_client.dataset.return_value.list_items.return_value = MagicMock(items=items)

        scraper.client = mock_client
        scraper.actor_id = "test/actor"

        result = scraper.search_posts("error query", limit=10)
        assert len(result) == 0


# ============================================================
# 11. END-TO-END: Ingestion → Analysis → COMPLETED
# ============================================================

class TestEndToEndIngestionAnalysisCompleted:
    """
    Full pipeline: mock Apify items → normalize → ingest → analyze → COMPLETED.
    """

    def setup_method(self):
        setup_db()

    def test_full_pipeline_with_mixed_apify_items(self):
        """
        Apify returns 10 items (8 valid tweets + 2 error objects).
        Pipeline should: normalize 8, ingest 8, analyze all 8, mark job COMPLETED.
        """
        # Simulate 8 valid Apify tweets + 2 error objects
        apify_items = []
        for i in range(8):
            apify_items.append({
                "type": "tweet",
                "tweetId": f"e2e_tweet_{i}",
                "fullText": f"Meta ads ROAS is dropping for brand {i}, need help with campaigns",
                "url": f"https://x.com/e2e_user_{i}/status/e2e_tweet_{i}",
                "createdAt": "2026-08-20T12:00:00.000Z",
                "likeCount": i * 5,
                "replyCount": i,
                "viewCount": i * 100,
                "author": {
                    "userName": f"e2e_user_{i}",
                    "twitterId": f"e2e_uid_{i}" if i != 3 else "",  # user_3 has no twitterId
                    "name": f"E2E User {i}",
                    "followers": 1000 * (i + 1),
                    "following": i * 10,
                },
            })
        # 2 error objects
        apify_items.append({"type": "error", "error": "Invalid JSON from GraphQL API"})
        apify_items.append({"error": "Rate limit", "message": "Too many requests"})

        # Mock scraper that returns our normalized items
        class MockApifyScraper:
            def search_posts(self, query, limit=100):
                scraper = _make_scraper()
                return [p for p in (scraper._map_post(item) for item in apify_items) if p is not None]

            def fetch_profile(self, username):
                return None

        # Mock AI pipeline that always succeeds
        class MockAIPipeline:
            def analyze_post(self, post):
                class R:
                    pain_category = "ROAS Decline"
                    pain_evidence = "ROAS is dropping"
                    intent_level = "HIGH"
                    company_fit = "MEDIUM"
                    spotnxt_fit = "HIGH"
                    reasoning = "Relevant ecom founder"
                    disqualification_reason = None

                return {
                    "status": "success",
                    "ai_result": R(),
                    "score": 75,
                    "breakdown": {"pain": 25, "intent": 20},
                    "disqualification_reason": None,
                }

        with Session(engine) as session:
            job = SearchJob(keyword='"Meta ads" "ROAS"', status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(
            scraper=MockApifyScraper(),
            ai_pipeline=MockAIPipeline(),
        )
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            posts = session.exec(select(Post)).all()
            analyses = session.exec(select(ProspectAnalysis)).all()

            # Job should be COMPLETED
            assert job.status == "COMPLETED", f"Job status: {job.status}"

            # 8 posts persisted (2 error objects filtered out)
            assert len(posts) == 8, f"Expected 8 posts, got {len(posts)}"
            assert job.posts_fetched == 8

            # 8 analyses created (one per post)
            assert len(analyses) == 8, f"Expected 8 analyses, got {len(analyses)}"

            # user_3 should use username fallback
            user3_profile = session.exec(
                select(SocialProfile).where(SocialProfile.platform_user_id == "username_e2e_user_3")
            ).first()
            assert user3_profile is not None, "user_3 should have username-based profile"
            assert user3_profile.username == "e2e_user_3"

            # All other users should use twitterId
            user0_profile = session.exec(
                select(SocialProfile).where(SocialProfile.platform_user_id == "e2e_uid_0")
            ).first()
            assert user0_profile is not None

            # All analyses should have score 75
            for a in analyses:
                assert a.total_score == 75
                assert a.pain_category == "ROAS Decline"

    def test_all_errors_marks_job_failed(self):
        """When Apify returns only error objects, job should be FAILED."""

        class ErrorOnlyScraper:
            def search_posts(self, query, limit=100):
                return []  # All items were errors, nothing normalized

            def fetch_profile(self, username):
                return None

        with Session(engine) as session:
            job = SearchJob(keyword="error only query", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(
            scraper=ErrorOnlyScraper(),
            ai_pipeline=MagicMock(),
        )
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "FAILED"
            assert "0 posts" in (job.error_message or "").lower() or "no posts" in (job.error_message or "").lower()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
