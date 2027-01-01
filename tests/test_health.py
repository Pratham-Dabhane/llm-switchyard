import asyncio

from fastapi.testclient import TestClient

import app as app_module
from stats import health_summary

client = TestClient(app_module.app)
BODY = {"messages": [{"role": "user", "content": "Hello"}]}


def record(ok=True, error_class=None, latency_ms=100):
    return {"ts": 0, "ok": ok, "error_class": error_class, "latency_ms": latency_ms}


def test_percentiles_nearest_rank():
    records = [record(latency_ms=ms) for ms in range(100, 1001, 100)]
    summary = health_summary(records)
    assert summary["p50_latency_ms"] == 500
    assert summary["p95_latency_ms"] == 1000


def test_success_rate_and_error_counts():
    records = [record() for _ in range(8)] + [
        record(ok=False, error_class="provider_rate_limited") for _ in range(2)
    ]
    summary = health_summary(records)
    assert summary["attempts_in_window"] == 10
    assert summary["success_rate"] == 0.8
    assert summary["error_counts"] == {"provider_rate_limited": 2}


def test_window_keeps_only_last_100(counter_store):
    async def fill():
        for ms in range(101):
            await counter_store.record("gemini", None, ms)

    asyncio.run(fill())
    gemini = client.get("/stats").json()["providers"]["gemini"]
    assert gemini["attempts_in_window"] == 100
    # Oldest attempt (0 ms) pushed out: window is 1..100 ms, p50 = 50.
    assert gemini["p50_latency_ms"] == 50


def test_empty_window_is_null_not_zero():
    summary = health_summary([])
    assert summary == {
        "attempts_in_window": 0,
        "success_rate": None,
        "p50_latency_ms": None,
        "p95_latency_ms": None,
        "error_counts": {},
    }
    groq = client.get("/stats").json()["providers"]["groq"]
    assert groq["success_rate"] is None
    assert groq["p50_latency_ms"] is None
    assert groq["attempts_in_window"] == 0


def test_redis_down_chat_answers_and_stats_degrades(monkeypatch):
    class DownStore:
        async def record(self, *args):
            raise ConnectionError

        async def snapshot(self):
            raise ConnectionError

    monkeypatch.setattr(app_module, "counter_store", DownStore())
    assert client.post("/v1/chat", json={**BODY, "provider": "mock"}).status_code == 200
    stats = client.get("/stats")
    assert stats.status_code == 200
    assert stats.json()["available"] is False
    for item in stats.json()["providers"].values():
        assert item["attempts_in_window"] == 0
        assert item["success_rate"] is None
