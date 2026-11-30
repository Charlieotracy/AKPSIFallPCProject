"""Contract tests using the wire shapes from the OpenRouter Decisions reference."""

import httpx
import pytest

from app.agent.jev.client import OPENROUTER_URL, JevClient, JevUnavailableError
from app.agent.jev.decide import decide
from app.agent.jev.questions import QUESTIONS


def test_openrouter_batch(monkeypatch):
    def send(url, *, json, headers, timeout):
        assert url == OPENROUTER_URL
        assert headers["Authorization"] == "Bearer unit-test"
        assert json["model"] == "typesafe/jev-1.14"
        assert json["state"] == {"text": "Open CS 577 sections"}
        assert "courses" in json["questions"]["route"]["criteria"]
        assert len(json["questions"]["rank_fit"]["criteria"]) == 5
        return httpx.Response(200, json={"answers": {
            "route": {"type": "choice", "choice": "courses", "confidence": 0.99},
            "ready": {"type": "noul", "noul": 0.02},
            "rank_fit": {"type": "score", "score": 3, "confidence": 0.81},
        }, "usage": {"cost": 0.00001}})

    monkeypatch.setattr(httpx, "post", send)
    client = JevClient(base_url="https://invalid.example", openrouter_key="unit-test")
    result = decide("Open CS 577 sections", {k: QUESTIONS[k] for k in ("route", "ready", "rank_fit")},
                    client=client)
    assert result["route"].source == "jev"
    assert result["ready"].answer is False
    assert result["ready"].confidence == pytest.approx(0.98)
    assert result["rank_fit"].answer == 0.75


@pytest.mark.parametrize("body", [
    {"answers": {}},
    {"answers": {"route": {"type": "choice", "choice": "unknown", "confidence": 1}}},
    {"answers": {"route": {"type": "noul", "noul": 1}}},
])
def test_unusable_answer_uses_fallback(monkeypatch, body):
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(200, json=body))
    result = decide("Find a course", {"route": QUESTIONS["route"]},
                    client=JevClient(openrouter_key="unit-test"))
    assert result["route"].source == "llm_fallback"


def test_unauthorized_response_is_not_retried(monkeypatch):
    calls = []

    def send(*args, **kwargs):
        calls.append(1)
        return httpx.Response(401)

    monkeypatch.setattr(httpx, "post", send)
    with pytest.raises(JevUnavailableError, match="401"):
        JevClient(openrouter_key="unit-test").decide_raw({}, {"route": QUESTIONS["route"]})
    assert len(calls) == 1
