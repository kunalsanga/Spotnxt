"""Small typed client for the Laya System One HTTP API."""
import logging
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

import httpx

from config import settings

logger = logging.getLogger("laya")

STRATEGIES = (
    "discount", "testimonial", "social_proof", "product_demo",
    "problem_solution", "urgency", "educational", "brand_awareness", "other",
)


class LayaError(Exception):
    """Laya is disabled, unreachable, or returned unusable data."""


@dataclass
class LayaDecision:
    priority: str
    investigate: bool
    creative_strategy: str
    decision_score: Optional[float] = None
    confidence: Optional[float] = None
    model: Optional[str] = None
    latency_ms: Optional[int] = None


def _answer_value(payload: Dict[str, Any], key: str) -> Any:
    """Normalize System One's answers map while accepting direct typed values."""
    answers = payload.get("answers", payload)
    if not isinstance(answers, dict) or key not in answers:
        raise LayaError(f"Laya response missing '{key}' answer")
    answer = answers[key]
    if isinstance(answer, dict):
        typed_field = {"priority": "choice", "creative_strategy": "choice", "investigate": "noul", "decision_score": "score"}.get(key)
        if typed_field and typed_field in answer:
            return answer[typed_field]
        for field in ("value", "label", "answer", "score", "probability"):
            if field in answer:
                return answer[field]
    return answer


def normalize_response(payload: Any, model: Optional[str] = None, latency_ms: Optional[int] = None) -> LayaDecision:
    if not isinstance(payload, dict):
        raise LayaError("Laya response must be an object")
    priority = str(_answer_value(payload, "priority")).strip().lower()
    if priority not in {"low", "medium", "high"}:
        raise LayaError("Laya returned an unknown priority")
    investigate_raw = _answer_value(payload, "investigate")
    if isinstance(investigate_raw, bool):
        investigate = investigate_raw
    elif isinstance(investigate_raw, (int, float)) and 0 <= investigate_raw <= 1:
        investigate = investigate_raw >= 0.5
    elif isinstance(investigate_raw, str) and investigate_raw.strip().lower() in {"true", "yes"}:
        investigate = True
    elif isinstance(investigate_raw, str) and investigate_raw.strip().lower() in {"false", "no"}:
        investigate = False
    else:
        raise LayaError("Laya returned an invalid investigate decision")
    strategy = str(_answer_value(payload, "creative_strategy")).strip().lower()
    if strategy not in STRATEGIES:
        raise LayaError("Laya returned an unknown creative strategy")

    def optional_number(key: str, maximum: float = 1.0, scale: float = 1.0) -> Optional[float]:
        value = _answer_value(payload, key) if key in payload.get("answers", payload) else None
        if value is None:
            return None
        try:
            value = float(value)
        except (TypeError, ValueError) as exc:
            raise LayaError(f"Laya returned invalid {key}") from exc
        if not 0 <= value <= maximum:
            raise LayaError(f"Laya {key} is outside its supported range")
        return value * scale

    answers = payload.get("answers", payload)
    priority_answer = answers.get("priority") if isinstance(answers, dict) else None
    confidence_value = priority_answer.get("confidence") if isinstance(priority_answer, dict) else None
    if confidence_value is None:
        confidence_value = optional_number("confidence")
    try:
        confidence = float(confidence_value) if confidence_value is not None else None
    except (TypeError, ValueError) as exc:
        raise LayaError("Laya returned invalid confidence") from exc
    if confidence is not None and not 0 <= confidence <= 1:
        raise LayaError("Laya confidence must be between 0 and 1")
    raw_score = optional_number("decision_score", 2, 50)

    return LayaDecision(priority, investigate, strategy, raw_score, confidence, model or payload.get("model"), latency_ms)


class LayaService:
    def __init__(self, base_url: Optional[str] = None, api_key: Optional[str] = None,
                 model: Optional[str] = None, timeout: Optional[float] = None,
                 client: Optional[httpx.AsyncClient] = None):
        self.base_url = (base_url if base_url is not None else settings.LAYA_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.LAYA_API_KEY
        self.model = model if model is not None else settings.LAYA_MODEL
        self.timeout = timeout if timeout is not None else settings.LAYA_TIMEOUT_SECONDS
        self.client = client

    async def analyze(self, ad: Dict[str, Any]) -> LayaDecision:
        if not settings.LAYA_ENABLED or not self.base_url:
            raise LayaError("Laya is not configured")
        payload = {
            "state": ad,
            "questions": {
                "priority": {"type": "choice", "instructions": "How much attention should this competitor ad receive? This is an AI triage decision, not a Meta performance result.", "criteria": {"low": "Limited observable signals", "medium": "Some meaningful observable signals", "high": "Strong observable signals warranting attention"}},
                "investigate": {"type": "noul", "instructions": "Should a human or deeper analysis investigate this ad based on the supplied intelligence?"},
                "creative_strategy": {"type": "choice", "instructions": "Classify the ad's apparent creative strategy from supplied copy and metadata.", "criteria": {name: name.replace("_", " ") for name in STRATEGIES}},
                "decision_score": {"type": "score", "instructions": "How strong is the evidence-based need to review this ad?", "criteria": ["No notable observable signals", "Some meaningful observable signals", "Strong observable signals warranting review"]},
            },
        }
        if self.model:
            payload["model"] = self.model
        start = time.perf_counter()
        logger.info("Laya request started model=%s ad_id=%s", self.model or "router", ad.get("ad_id"))
        try:
            if self.client:
                response = await self.client.post(self.base_url + "/v1/systemone", json=payload, headers=self._headers(), timeout=self.timeout)
            else:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(self.base_url + "/v1/systemone", json=payload, headers=self._headers())
            response.raise_for_status()
            latency = round((time.perf_counter() - start) * 1000)
            decision = normalize_response(response.json(), self.model, latency)
            logger.info("Laya success model=%s latency_ms=%d priority=%s investigate=%s", decision.model or "router", latency, decision.priority, decision.investigate)
            return decision
        except (httpx.HTTPError, ValueError, LayaError) as exc:
            logger.warning("Laya request failed model=%s latency_ms=%d error=%s", self.model or "router", round((time.perf_counter() - start) * 1000), type(exc).__name__)
            if isinstance(exc, LayaError):
                raise
            raise LayaError("Laya request failed") from exc

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers
