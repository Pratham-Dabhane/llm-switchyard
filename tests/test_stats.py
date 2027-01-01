from fastapi.testclient import TestClient

import app as app_module
from providers import ProviderError
from stats import PROVIDERS

client = TestClient(app_module.app)
BODY = {"messages": [{"role": "user", "content": "Hello"}]}


def test_attempt_counters(monkeypatch, counter_store):
    async def fail(request):
        raise ProviderError("provider_rate_limited", True, "gemini")

    async def succeed(request):
        return await app_module.mock_provider.complete(request)

    monkeypatch.setattr(app_module.gemini_provider, "complete", fail)
    monkeypatch.setattr(app_module.groq_provider, "complete", succeed)
    assert client.post("/v1/chat", json=BODY).status_code == 200
    data = client.get("/stats").json()
    assert data["available"] is True
    assert set(data["providers"]) == set(PROVIDERS)
    gemini = data["providers"]["gemini"]
    groq = data["providers"]["groq"]
    assert gemini["requests"] == gemini["latency_count"] == 1
    assert gemini["failures"] == {"provider_rate_limited": 1}
    assert groq["requests"] == groq["successes"] == groq["latency_count"] == 1
    assert groq["latency_total_ms"] >= 0


def test_redis_down_does_not_fail_chat(monkeypatch):
    class DownStore:
        async def record(self, *args):
            raise ConnectionError

        async def snapshot(self):
            raise ConnectionError

    monkeypatch.setattr(app_module, "counter_store", DownStore())
    response = client.post("/v1/chat", json={**BODY, "provider": "mock"})
    assert response.status_code == 200
    stats = client.get("/stats")
    assert stats.status_code == 200
    assert stats.json()["available"] is False
    assert all(item["requests"] == 0 for item in stats.json()["providers"].values())


def test_stats_shape():
    response = client.get("/stats")
    data = response.json()
    assert data["request_id"] == response.headers["X-Request-ID"]
    assert set(data) == {"request_id", "available", "providers"}
    for item in data["providers"].values():
        assert set(item) == {"requests", "successes", "failures", "latency_total_ms", "latency_count",
                             "attempts_in_window", "success_rate", "p50_latency_ms",
                             "p95_latency_ms", "error_counts"}
