import json

import httpx
from fastapi.testclient import TestClient

import app as app_module
from providers import GeminiProvider, OpenAICompatibleProvider


client = TestClient(app_module.app)
BODY = {"messages": [{"role": "user", "content": "Hello"}]}


def install(monkeypatch, gemini, groq, zai):
    monkeypatch.setattr(app_module, "gemini_provider",
                        GeminiProvider("key", "gemini-test", httpx.MockTransport(gemini)))
    monkeypatch.setattr(app_module, "groq_provider", OpenAICompatibleProvider(
        "groq", "https://api.groq.com/openai/v1", "key", "groq-test", httpx.MockTransport(groq)))
    monkeypatch.setattr(app_module, "zai_provider", OpenAICompatibleProvider(
        "zai", "https://api.z.ai/api/paas/v4", "key", "zai-test", httpx.MockTransport(zai)))


def success(content="Hello back", reason="stop"):
    return httpx.Response(200, json={
        "choices": [{"message": {"content": content}, "finish_reason": reason}],
        "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5},
    })


def unexpected(request):
    raise AssertionError("Unexpected provider call")


def test_rate_limit_fallback_and_groq_body(monkeypatch):
    captured = {}

    def groq(request):
        captured["url"] = str(request.url)
        captured["auth"] = request.headers["Authorization"]
        captured["body"] = json.loads(request.content)
        return success()

    install(monkeypatch, lambda r: httpx.Response(429), groq, unexpected)
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 200
    assert response.json()["attempts"] == [
        {"provider": "gemini", "status": "failed", "error_code": "provider_rate_limited"},
        {"provider": "groq", "status": "success"},
    ]
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["auth"] == "Bearer key"
    assert captured["body"] == {
        "model": "groq-test", "messages": BODY["messages"], "temperature": 0.2,
        "max_tokens": 512, "reasoning_effort": "low", "include_reasoning": False,
    }


def test_bad_request_no_fallback(monkeypatch):
    install(monkeypatch, unexpected, unexpected, unexpected)
    response = client.post("/v1/chat", json={"messages": []})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["attempts"] == [
        {"provider": "gateway", "status": "failed", "error_code": "invalid_request"}]


def test_gemini_invalid_key_falls_back(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(400, json={"error": {
        "status": "INVALID_ARGUMENT",
        "details": [{"reason": "API_KEY_INVALID"}],
    }}), lambda r: success(), unexpected)
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 200
    assert response.json()["provider"] == "groq"
    assert response.json()["attempts"][0]["error_code"] == "provider_auth_error"


def test_other_provider_400_falls_back(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(400, json={"error": {
        "status": "INVALID_ARGUMENT",
    }}), lambda r: success(), unexpected)
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 200
    assert response.json()["attempts"][0]["error_code"] == "provider_error"


def test_all_fail(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(503), lambda r: httpx.Response(401),
            lambda r: httpx.Response(429))
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "all_providers_failed"
    assert [a["provider"] for a in response.json()["attempts"]] == ["gemini", "groq", "zai"]


def test_pinned_groq_failure(monkeypatch):
    install(monkeypatch, unexpected, lambda r: httpx.Response(429), unexpected)
    response = client.post("/v1/chat", json={**BODY, "provider": "groq"})
    assert response.status_code == 429
    assert response.json()["attempts"] == [
        {"provider": "groq", "status": "failed", "error_code": "provider_rate_limited"}]


def test_zai_body(monkeypatch):
    captured = {}

    def zai(request):
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return success()

    install(monkeypatch, unexpected, unexpected, zai)
    response = client.post("/v1/chat", json={**BODY, "provider": "zai"})
    assert response.status_code == 200
    assert captured["url"] == "https://api.z.ai/api/paas/v4/chat/completions"
    assert captured["body"]["thinking"] == {"type": "disabled"}


def test_empty_length_falls_back(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(429), lambda r: success("  ", "length"),
            lambda r: success("Recovered"))
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 200
    assert response.json()["provider"] == "zai"
    assert response.json()["attempts"][1] == {
        "provider": "groq", "status": "failed", "error_code": "provider_error"}


def test_empty_gemini_falls_back(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": " "}]}, "finishReason": "MAX_TOKENS"}]
    }), lambda r: success(), unexpected)
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 200
    assert response.json()["attempts"][0]["error_code"] == "provider_error"
