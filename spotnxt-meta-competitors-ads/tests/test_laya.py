import httpx
import pytest

from services.laya_service import LayaError, LayaService, normalize_response


@pytest.fixture
def valid_response():
    return {"model": "laya-typed-decisions", "answers": {
        "priority": {"type": "choice", "choice": "high", "confidence": 0.87},
        "investigate": {"type": "noul", "noul": 0.91, "confidence": 0.91},
        "creative_strategy": {"type": "choice", "choice": "problem_solution"},
        "decision_score": {"type": "score", "score": 1.64, "confidence": 0.76},
    }}


def test_normalize_system_one_response(valid_response):
    decision = normalize_response(valid_response, model="typed-decisions", latency_ms=12)
    assert (decision.priority, decision.investigate, decision.creative_strategy) == ("high", True, "problem_solution")
    assert decision.confidence == 0.87
    assert decision.decision_score == 82
    assert decision.latency_ms == 12
    assert decision.model == "typed-decisions"


@pytest.mark.parametrize("payload", [None, {}, {"answers": {"priority": "critical", "investigate": True, "creative_strategy": "bad"}}])
def test_malformed_or_unexpected_response_rejected(payload):
    with pytest.raises(LayaError):
        normalize_response(payload)


@pytest.mark.asyncio
async def test_service_calls_system_one_with_auth(valid_response):
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(200, json=valid_response)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    service = LayaService("http://laya.test", "test-secret", "typed-decisions", client=client)
    decision = await service.analyze({"ad_id": "sample"})
    assert decision.priority == "high"
    assert requests[0].url.path == "/v1/systemone"
    assert requests[0].headers["authorization"] == "Bearer test-secret"
    await client.aclose()


@pytest.mark.asyncio
async def test_service_timeout_and_http_failure_are_safe():
    async def handler(request):
        raise httpx.ReadTimeout("slow")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    service = LayaService("http://laya.test", client=client, timeout=0.01)
    with pytest.raises(LayaError):
        await service.analyze({})
    await client.aclose()


@pytest.mark.asyncio
async def test_service_disabled_without_endpoint(monkeypatch):
    monkeypatch.setattr("services.laya_service.settings.LAYA_ENABLED", True)
    service = LayaService(base_url="")
    with pytest.raises(LayaError, match="not configured"):
        await service.analyze({})


def test_config_has_safe_defaults():
    from config import settings
    assert settings.LAYA_BASE_URL == ""
    assert settings.LAYA_GPT_RAG_ROUTING_ENABLED is False
    assert settings.LAYA_TIMEOUT_SECONDS > 0


@pytest.mark.asyncio
async def test_decision_input_reuses_existing_fields(monkeypatch):
    from types import SimpleNamespace
    from services.laya_decision_service import ad_decision_input
    ad = SimpleNamespace(competitor_id="brand", ad_id="ad", days_running=12, days_active=3,
        creative_reuse_count=4, platforms=["Instagram"], platform_count=1,
        estimated_spend=10.0, estimated_reach=20.0, actual_spend="reported range",
        actual_reach=None, high_signal_score=71, signal_reasons=["long running"],
        advertiser_active_ad_count=5, page_name="Page", ad_copy_text="copy",
        headline="headline", description=None, cta_type="Shop", media_type="image",
        destination_type="website")
    data = ad_decision_input(ad)
    assert data["existing_signal_score"] == 71
    assert data["creative_reuse_count"] == 4
    assert data["estimated_spend"] == 10.0


@pytest.mark.asyncio
async def test_persistence_upserts_and_gpt_routing_is_opt_in(monkeypatch):
    from services.laya_decision_service import analyze_and_store
    from services.laya_service import LayaDecision
    from models import LayaAdDecision

    class FakeResult:
        def scalar_one_or_none(self):
            return stored

    class FakeDb:
        def __init__(self):
            self.added = []
            self.commits = 0
        async def execute(self, statement):
            return FakeResult()
        def add(self, row):
            self.added.append(row)
        async def commit(self):
            self.commits += 1
        async def refresh(self, row):
            row.created_at = None
            row.updated_at = None

    class FakeLaya:
        async def analyze(self, data):
            return LayaDecision("high", True, "discount", 0.8, 0.9, "mock", 4)

    monkeypatch.setattr("services.laya_decision_service.settings.LAYA_GPT_RAG_ROUTING_ENABLED", False)
    from types import SimpleNamespace
    ad = SimpleNamespace(ad_id="one", competitor_id="brand", days_running=2, days_active=2,
        creative_reuse_count=1, platforms=[], platform_count=0, estimated_spend=None,
        estimated_reach=None, actual_spend=None, actual_reach=None, high_signal_score=1,
        signal_reasons=[], advertiser_active_ad_count=0, page_name=None, ad_copy_text=None,
        headline=None, description=None, cta_type=None, media_type=None, destination_type=None)
    stored = LayaAdDecision(ad_id="one", brand="old", priority="low", investigate=False,
        creative_strategy="other", gpt_rag_eligible=False)
    db = FakeDb()
    result = await analyze_and_store(db, ad, FakeLaya())
    assert result["priority"] == "high"
    assert result["gpt_rag_eligible"] is False
    assert stored.priority == "high"
    assert db.commits == 1


def test_creative_strategy_controlled_set():
    from services.laya_service import STRATEGIES
    assert set(STRATEGIES) == {"discount", "testimonial", "social_proof", "product_demo", "problem_solution", "urgency", "educational", "brand_awareness", "other"}


@pytest.mark.asyncio
async def test_persistence_inserts_when_no_prior_decision(monkeypatch):
    from types import SimpleNamespace
    from services.laya_decision_service import analyze_and_store
    from services.laya_service import LayaDecision

    class Result:
        def scalar_one_or_none(self):
            return None
    class Db:
        def __init__(self):
            self.added = []
        async def execute(self, statement):
            return Result()
        def add(self, row):
            self.added.append(row)
        async def commit(self):
            pass
        async def refresh(self, row):
            pass
    class FakeLaya:
        async def analyze(self, data):
            return LayaDecision("medium", False, "educational")

    ad = SimpleNamespace(ad_id="new", competitor_id="brand", days_running=None, days_active=1,
        creative_reuse_count=1, platforms=None, platform_count=0, estimated_spend=None,
        estimated_reach=None, actual_spend=None, actual_reach=None, high_signal_score=None,
        signal_reasons=None, advertiser_active_ad_count=0, page_name=None, ad_copy_text=None,
        headline=None, description=None, cta_type=None, media_type=None, destination_type=None)
    db = Db()
    response = await analyze_and_store(db, ad, FakeLaya())
    assert len(db.added) == 1
    assert db.added[0].ad_id == "new"
    assert response["priority"] == "medium"


@pytest.mark.asyncio
async def test_analysis_endpoint_returns_unavailable_without_fake_decision(monkeypatch):
    from fastapi import HTTPException
    import main

    class Result:
        def scalar_one_or_none(self):
            return type("Ad", (), {"ad_id": "ad"})()
    class Db:
        async def execute(self, statement):
            return Result()
        async def rollback(self):
            pass
    async def unavailable(db, ad):
        raise LayaError("offline")
    monkeypatch.setattr(main, "analyze_and_store", unavailable)
    with pytest.raises(HTTPException) as error:
        await main.laya_ad_analysis_endpoint("ad", Db())
    assert error.value.status_code == 503
    assert "priority" not in str(error.value.detail)
