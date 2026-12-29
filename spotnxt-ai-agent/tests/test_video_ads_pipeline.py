"""tests/test_video_ads_pipeline.py

Unit tests for the AI video-ads generation pipeline.

Covers:
  - Each agent independently (mock LLM)
  - Each engine independently (mock external APIs)
  - Orchestrator end-to-end (mock all agents/engines)
  - API routes (mock orchestrator + DB)
  - Continuity engine similarity logic
  - Ad Reviewer approval and rejection cases

No real API calls are made — all external services are mocked.

Run with:
    pytest tests/test_video_ads_pipeline.py -v
"""

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient


# ===========================================================================
# 1.  AGENT TESTS
# ===========================================================================

class TestCreativeDirectorAgent:
    """Unit tests for CreativeDirectorAgent."""

    @pytest.mark.asyncio
    async def test_returns_string(self):
        """Agent returns a non-empty string on LLM success."""
        from services.video_ads.agents.creative_director import CreativeDirectorAgent

        mock_response = MagicMock()
        mock_response.choices[0].message.content = "Campaign Title: Test\nCore Brief: Great product."

        with patch("services.video_ads.agents.creative_director.LLMService") as MockLLM:
            instance = MockLLM.return_value
            instance.client.chat.completions.create = AsyncMock(return_value=mock_response)
            instance.deployment = "gpt-4o"

            result = await CreativeDirectorAgent.generate_brief({
                "title": "Test Campaign",
                "brief": "A great product",
                "audience": {"region": "urban", "age_group": "25-40"},
            })

        assert isinstance(result, str)
        assert len(result) > 0

    @pytest.mark.asyncio
    async def test_graceful_fallback_on_llm_error(self):
        """Agent returns structured fallback string when LLM raises exception."""
        from services.video_ads.agents.creative_director import CreativeDirectorAgent

        with patch("services.video_ads.agents.creative_director.LLMService") as MockLLM:
            instance = MockLLM.return_value
            instance.client.chat.completions.create = AsyncMock(
                side_effect=Exception("LLM unavailable")
            )
            instance.deployment = "gpt-4o"

            result = await CreativeDirectorAgent.generate_brief({
                "title": "Fallback Test",
                "brief": "Some brief",
                "audience": {},
            })

        assert "Fallback Test" in result


class TestScriptWriterAgent:
    """Unit tests for ScriptWriterAgent."""

    @pytest.mark.asyncio
    async def test_script_contains_all_segments(self):
        """Script contains all 5 marketing segment labels."""
        from services.video_ads.agents.script_writer import ScriptWriterAgent

        script_content = (
            "[HOOK 0-3s]\nGrab attention!\n"
            "[PROBLEM 3-10s]\nPain point.\n"
            "[SOLUTION 10-20s]\nOur product solves it.\n"
            "[VALUE 20-26s]\nTop benefits.\n"
            "[CTA 26-30s]\nBuy now!"
        )
        mock_response = MagicMock()
        mock_response.choices[0].message.content = script_content

        with patch("services.video_ads.agents.script_writer.LLMService") as MockLLM:
            instance = MockLLM.return_value
            instance.client.chat.completions.create = AsyncMock(return_value=mock_response)
            instance.deployment = "gpt-4o"

            result = await ScriptWriterAgent.write_script("Some creative brief")

        for segment in ["HOOK", "PROBLEM", "SOLUTION", "VALUE", "CTA"]:
            assert segment in result

    @pytest.mark.asyncio
    async def test_fallback_script_on_error(self):
        """Returns fallback script when LLM fails."""
        from services.video_ads.agents.script_writer import ScriptWriterAgent

        with patch("services.video_ads.agents.script_writer.LLMService") as MockLLM:
            instance = MockLLM.return_value
            instance.client.chat.completions.create = AsyncMock(
                side_effect=Exception("timeout")
            )
            instance.deployment = "gpt-4o"

            result = await ScriptWriterAgent.write_script("brief")

        assert isinstance(result, str)
        assert "CTA" in result


class TestStoryboardPlannerAgent:
    """Unit tests for StoryboardPlannerAgent."""

    @pytest.mark.asyncio
    async def test_returns_list_of_5_scenes(self):
        """LLM returns valid JSON → storyboard has 5 scene dicts."""
        import json
        from services.video_ads.agents.storyboard_planner import StoryboardPlannerAgent

        scenes = [
            {"scene": i + 1, "segment": s, "description": f"Scene {i+1}",
             "supertext": "", "action": "Characters act."}
            for i, s in enumerate(["HOOK", "PROBLEM", "SOLUTION", "VALUE", "CTA"])
        ]
        mock_response = MagicMock()
        mock_response.choices[0].message.content = json.dumps(scenes)

        with patch("services.video_ads.agents.storyboard_planner.LLMService") as MockLLM:
            instance = MockLLM.return_value
            instance.client.chat.completions.create = AsyncMock(return_value=mock_response)
            instance.deployment = "gpt-4o"

            result = await StoryboardPlannerAgent.plan_storyboard("[HOOK]\nHello\n[CTA]\nBuy!")

        assert isinstance(result, list)
        assert len(result) == 5
        assert result[0]["scene"] == 1

    @pytest.mark.asyncio
    async def test_fallback_on_invalid_json(self):
        """Invalid JSON from LLM → returns 5-scene fallback list."""
        from services.video_ads.agents.storyboard_planner import StoryboardPlannerAgent

        mock_response = MagicMock()
        mock_response.choices[0].message.content = "not json at all"

        with patch("services.video_ads.agents.storyboard_planner.LLMService") as MockLLM:
            instance = MockLLM.return_value
            instance.client.chat.completions.create = AsyncMock(return_value=mock_response)
            instance.deployment = "gpt-4o"

            result = await StoryboardPlannerAgent.plan_storyboard("[HOOK]\nHook\n[PROBLEM]\nProb")

        assert isinstance(result, list)
        assert len(result) == 5


# ===========================================================================
# 2.  ENGINE TESTS
# ===========================================================================

class TestAvatarCastingAgent:
    """Unit tests for AvatarCastingAgent."""

    @pytest.mark.asyncio
    async def test_returns_at_most_3_avatars(self):
        from services.video_ads.agents.avatar_casting import AvatarCastingAgent
        avatars = await AvatarCastingAgent.select_avatars({"region": "urban", "age_group": "25-35"})
        assert 1 <= len(avatars) <= 3

    @pytest.mark.asyncio
    async def test_empty_audience_still_returns_avatars(self):
        from services.video_ads.agents.avatar_casting import AvatarCastingAgent
        avatars = await AvatarCastingAgent.select_avatars({})
        assert len(avatars) >= 1

    @pytest.mark.asyncio
    async def test_avatar_has_required_keys(self):
        from services.video_ads.agents.avatar_casting import AvatarCastingAgent
        avatars = await AvatarCastingAgent.select_avatars({"region": "urban"})
        for av in avatars:
            assert "id" in av
            assert "archetype" in av


class TestCinematographyEngine:
    """Unit tests for CinematographyEngine."""

    @pytest.mark.asyncio
    async def test_one_spec_per_scene(self):
        from services.video_ads.engines.cinematography import CinematographyEngine
        storyboard = [{"scene": i + 1, "description": f"Scene {i+1}"} for i in range(5)]
        plan = await CinematographyEngine.plan(storyboard)
        assert len(plan) == 5
        for scene in plan:
            assert "cinematography" in scene
            assert "shot" in scene["cinematography"]
            assert "lens" in scene["cinematography"]

    @pytest.mark.asyncio
    async def test_shot_types_rotate(self):
        from services.video_ads.engines.cinematography import CinematographyEngine
        storyboard = [{"scene": i + 1, "description": "x"} for i in range(10)]
        plan = await CinematographyEngine.plan(storyboard)
        shots = [s["cinematography"]["shot"] for s in plan]
        # With 10 scenes and 5 shot types, there must be at least some repetition
        assert len(set(shots)) <= 5


class TestAdReviewerAgent:
    """Unit tests for AdReviewerAgent."""

    @pytest.mark.asyncio
    async def test_approve_valid_ad(self):
        from services.video_ads.agents.reviewer import AdReviewerAgent

        script = "[HOOK 0-3s]\n[PROBLEM 3-10s]\n[SOLUTION 10-20s]\n[VALUE 20-26s]\n[CTA 26-30s]\nCall to action!"
        clips  = [{"scene": i + 1, "clip_url": f"gs://bucket/clip_{i}.mp4",
                   "continuity_ok": True} for i in range(5)]
        audio  = {"mixed_audio_url": "gs://bucket/audio.mp3"}

        result = await AdReviewerAgent.review(
            script=script,
            validated_clips=clips,
            audio=audio,
            flagged_scenes=[],
        )

        assert result.approved is True
        assert result.score > 50
        assert result.issues == []

    @pytest.mark.asyncio
    async def test_reject_missing_cta(self):
        from services.video_ads.agents.reviewer import AdReviewerAgent

        script = "[HOOK 0-3s]\nHook\n[PROBLEM 3-10s]\nProblem"  # No CTA
        clips  = [{"scene": i + 1, "clip_url": f"gs://bucket/clip_{i}.mp4",
                   "continuity_ok": True} for i in range(5)]
        audio  = {"mixed_audio_url": "gs://bucket/audio.mp3"}

        result = await AdReviewerAgent.review(
            script=script, validated_clips=clips, audio=audio, flagged_scenes=[],
        )

        assert result.approved is False
        assert any("CTA" in issue or "cta" in issue.lower() for issue in result.issues)

    @pytest.mark.asyncio
    async def test_reject_insufficient_clips(self):
        from services.video_ads.agents.reviewer import AdReviewerAgent

        script = "[HOOK 0-3s]\n[PROBLEM]\n[SOLUTION]\n[VALUE]\n[CTA]\nBuy now!"
        clips  = [{"scene": 1, "clip_url": "gs://bucket/clip_1.mp4", "continuity_ok": True}]  # Only 1 clip
        audio  = {"mixed_audio_url": "gs://bucket/audio.mp3"}

        result = await AdReviewerAgent.review(
            script=script, validated_clips=clips, audio=audio, flagged_scenes=[],
        )

        assert result.approved is False
        assert any("clip" in i.lower() for i in result.issues)


# ===========================================================================
# 3.  CONTINUITY ENGINE TESTS
# ===========================================================================

class TestContinuityEngine:
    """Unit tests for ContinuityEngine — mocks frame extraction and embedding."""

    @pytest.mark.asyncio
    async def test_all_scenes_pass_when_embeddings_identical(self):
        """All scenes pass when embeddings are identical (score = 1.0)."""
        from services.video_ads.engines.continuity import ContinuityEngine

        dummy_embedding = [0.5] * 128

        with patch.object(ContinuityEngine, "_embed_clip", AsyncMock(return_value=dummy_embedding)):
            clips = [{"scene": i + 1, "clip_url": f"gs://bucket/clip_{i}.mp4"} for i in range(5)]
            validated, flagged = await ContinuityEngine.enforce(clips)

        assert len(flagged) == 0
        assert all(c["continuity_ok"] for c in validated)

    @pytest.mark.asyncio
    async def test_scene_flagged_when_embedding_orthogonal(self):
        """Scene is flagged when embedding is orthogonal to previous (score ≈ 0)."""
        from services.video_ads.engines.continuity import ContinuityEngine

        embeddings = [
            [1.0] * 128 + [0.0] * 128,   # scene 1
            [0.0] * 128 + [1.0] * 128,   # scene 2 — orthogonal → low similarity
        ]
        call_count = {"n": 0}

        async def side_effect(clip):
            idx = call_count["n"]
            call_count["n"] += 1
            return embeddings[idx] if idx < len(embeddings) else None

        with patch.object(ContinuityEngine, "_embed_clip", side_effect=side_effect):
            clips = [{"scene": i + 1, "clip_url": f"gs://bucket/clip_{i}.mp4"} for i in range(2)]
            validated, flagged = await ContinuityEngine.enforce(clips)

        assert 2 in flagged

    @pytest.mark.asyncio
    async def test_none_embedding_does_not_crash(self):
        """If embedding fails (returns None), scene gets score 1.0 and is not flagged."""
        from services.video_ads.engines.continuity import ContinuityEngine

        with patch.object(ContinuityEngine, "_embed_clip", AsyncMock(return_value=None)):
            clips = [{"scene": 1, "clip_url": "gs://bucket/clip.mp4"}]
            validated, flagged = await ContinuityEngine.enforce(clips)

        assert len(flagged) == 0
        assert validated[0]["continuity_score"] == 1.0


# ===========================================================================
# 4.  ORCHESTRATOR TEST (end-to-end with all stages mocked)
# ===========================================================================

class TestOrchestrator:
    """End-to-end orchestrator test — all stages mocked, DB mocked."""

    @pytest.mark.asyncio
    async def test_happy_path_returns_workflow_id(self):
        """All stages succeed → returns a valid UUID string."""
        from services.video_ads import orchestrator

        # Build mock storyboard (5 scenes)
        storyboard = [
            {"scene": i + 1, "segment": s, "description": f"Scene {i+1}",
             "supertext": "", "action": ""}
            for i, s in enumerate(["HOOK", "PROBLEM", "SOLUTION", "VALUE", "CTA"])
        ]
        camera_plan = [
            {**scene, "cinematography": {"shot": "medium", "movement": "static",
                                          "lens": "50mm", "lighting": "natural"}}
            for scene in storyboard
        ]
        keyframes = [{"scene": i + 1, "prompt": "...", "image_url": f"gs://bucket/kf_{i}.png"}
                     for i in range(5)]
        clips     = [{"scene": i + 1, "prompt": "...", "clip_url": f"gs://bucket/clip_{i}.mp4",
                      "provider": "runway"} for i in range(5)]
        validated = [{**c, "continuity_score": 0.95, "continuity_ok": True} for c in clips]

        with (
            patch.object(orchestrator.CreativeDirectorAgent,  "generate_brief",
                         AsyncMock(return_value="Creative brief text")),
            patch.object(orchestrator.ScriptWriterAgent,      "write_script",
                         AsyncMock(return_value="[HOOK]\nH\n[PROBLEM]\nP\n[SOLUTION]\nS\n[VALUE]\nV\n[CTA]\nC")),
            patch.object(orchestrator.StoryboardPlannerAgent, "plan_storyboard",
                         AsyncMock(return_value=storyboard)),
            patch.object(orchestrator.AvatarCastingAgent,     "select_avatars",
                         AsyncMock(return_value=[{"id": "av_001", "archetype": "professional_male"}])),
            patch.object(orchestrator.CinematographyEngine,   "plan",
                         AsyncMock(return_value=camera_plan)),
            patch.object(orchestrator.ImageGenerationEngine,  "generate_keyframes",
                         AsyncMock(return_value=keyframes)),
            patch.object(orchestrator.VideoGenerationEngine,  "generate_clips",
                         AsyncMock(return_value=clips)),
            patch.object(orchestrator.ContinuityEngine,       "enforce",
                         AsyncMock(return_value=(validated, []))),
            patch.object(orchestrator.AudioEngine,            "synthesise",
                         AsyncMock(return_value={"mixed_audio_url": "gs://bucket/audio.mp3",
                                                 "voiceover_url": "gs://bucket/vo.mp3",
                                                 "music_url": "gs://bucket/music.mp3",
                                                 "voice_id": "v1", "music_style": "upbeat",
                                                 "duration_sec": 30})),
            patch.object(orchestrator.FinalRenderService,     "stitch_and_encode",
                         AsyncMock(return_value="gs://bucket/final.mp4")),
            patch("services.video_ads.orchestrator.AsyncSessionLocal") as MockSession,
        ):
            # Mock the DB session and job object
            mock_job = MagicMock()
            mock_result = MagicMock()
            mock_result.scalars.return_value.first.return_value = None
            mock_db = AsyncMock()
            mock_db.execute = AsyncMock(return_value=mock_result)
            mock_db.add     = MagicMock()
            mock_db.flush   = AsyncMock()

            mock_ctx = AsyncMock()
            mock_ctx.__aenter__ = AsyncMock(return_value=mock_db)
            mock_ctx.__aexit__  = AsyncMock(return_value=False)

            mock_begin = AsyncMock()
            mock_begin.__aenter__ = AsyncMock(return_value=None)
            mock_begin.__aexit__  = AsyncMock(return_value=False)
            mock_db.begin = MagicMock(return_value=mock_begin)

            MockSession.return_value = mock_ctx

            result = await orchestrator.start_video_ads_workflow(
                {"title": "Test", "brief": "A brief", "audience": {}},
            )

        # Result should be a valid UUID
        parsed = uuid.UUID(result)
        assert str(parsed) == result


# ===========================================================================
# 5.  API ROUTE TESTS
# ===========================================================================

class TestVideoAdsAPIRoutes:
    """Integration-style tests for the video-ads FastAPI routes."""

    @pytest.mark.asyncio
    async def test_post_video_ads_returns_202(self):
        """POST /api/video-ads returns 202 with workflow_id and task_id."""
        from main import app
        from httpx import AsyncClient, ASGITransport

        mock_job = MagicMock()

        with (
            patch("api.routes.video_ads.VideoAdJob", return_value=mock_job),
            patch("api.routes.video_ads.get_async_db") as mock_get_db,
            patch("api.routes.video_ads.run_video_ad_workflow") as mock_task,
        ):
            mock_db = AsyncMock()
            mock_db.add    = MagicMock()
            mock_db.commit = AsyncMock()

            async def _override_db():
                yield mock_db

            mock_get_db.return_value = _override_db()

            mock_async_result = MagicMock()
            mock_async_result.id = "celery-task-id-123"
            mock_task.apply_async.return_value = mock_async_result

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    "/api/video-ads",
                    json={"title": "Test Ad", "brief": "A product", "audience": {}},
                    headers={"Authorization": "Bearer testtoken"},
                )

        assert resp.status_code == 202
        body = resp.json()
        assert "workflow_id" in body
        assert body["status"] == "queued"

    @pytest.mark.asyncio
    async def test_get_video_ads_not_found(self):
        """GET /api/video-ads/{unknown_id} returns 404."""
        from main import app
        from httpx import AsyncClient, ASGITransport

        fake_id = str(uuid.uuid4())

        with patch("api.routes.video_ads.get_async_db") as mock_get_db:
            mock_db = AsyncMock()
            mock_result = MagicMock()
            mock_result.scalars.return_value.first.return_value = None
            mock_db.execute = AsyncMock(return_value=mock_result)

            async def _override_db():
                yield mock_db

            mock_get_db.return_value = _override_db()

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.get(
                    f"/api/video-ads/{fake_id}",
                    headers={"Authorization": "Bearer testtoken"},
                )

        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_get_video_ads_invalid_uuid(self):
        """GET /api/video-ads/not-a-uuid returns 400."""
        from main import app
        from httpx import AsyncClient, ASGITransport

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/api/video-ads/not-a-valid-uuid",
                headers={"Authorization": "Bearer testtoken"},
            )

        assert resp.status_code == 400
