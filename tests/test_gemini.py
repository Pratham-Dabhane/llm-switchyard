import json

import httpx
import pytest
from fastapi.testclient import TestClient

import app as app_module
from providers import GeminiProvider


client = TestClient(app_module.app)
BODY = {
    "provider": "gemini",
    "messages": [
        {"role": "system", "content": "Be brief"},
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi"},
        {"role": "user", "content": "Continue"},
    ],
    "temperature": 0.4,
    "max_tokens": 123,
}


def install_transport(monkeypatch, handler):
    provider = GeminiProvider("test-key", "test-model", httpx.MockTransport(handler))
    monkeypatch.setattr(app_module, "gemini_provider", provider)


def test_translation_and_success(monkeypatch):
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["key"] = request.headers["x-goog-api-key"]
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": "Good"}, {"text": " day"}]},
                            "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2, "totalTokenCount": 6},
        })

    install_transport(monkeypatch, handler)
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 200
    assert captured["url"] == "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent"
    assert captured["key"] == "test-key"
    assert captured["body"] == {
        "systemInstruction": {"parts": [{"text": "Be brief"}]},
        "contents": [
            {"role": "user", "parts": [{"text": "Hello"}]},
            {"role": "model", "parts": [{"text": "Hi"}]},
            {"role": "user", "parts": [{"text": "Continue"}]},
        ],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 123},
    }
    data = response.json()
    assert data["request_id"] == response.headers["X-Request-ID"]
    assert data["provider"] == "gemini"
    assert data["model"] == "test-model"
    assert data["content"] == "Good day"
    assert data["finish_reason"] == "stop"
    assert data["usage"] == {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6}


@pytest.mark.parametrize(("status", "payload", "expected", "code", "retryable"), [
    (200, {"promptFeedback": {"blockReason": "SAFETY"}}, 422, "content_blocked", False),
    (429, {}, 429, "provider_rate_limited", True),
    (401, {}, 502, "provider_auth_error", False),
    (403, {}, 502, "provider_auth_error", False),
    (503, {}, 502, "provider_error", True),
])
def test_error_mapping(monkeypatch, status, payload, expected, code, retryable):
    install_transport(monkeypatch, lambda request: httpx.Response(status, json=payload))
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == expected
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["retryable"] is retryable
    assert response.json()["error"]["provider"] == "gemini"


def test_timeout(monkeypatch):
    def handler(request):
        raise httpx.ReadTimeout("simulated", request=request)

    install_transport(monkeypatch, handler)
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "provider_timeout"
    assert response.json()["error"]["retryable"] is True


def test_length_and_missing_usage(monkeypatch):
    install_transport(monkeypatch, lambda request: httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": "Partial"}]}, "finishReason": "MAX_TOKENS"}],
    }))
    response = client.post("/v1/chat", json=BODY)
    assert response.status_code == 200
    assert response.json()["finish_reason"] == "length"
    assert response.json()["usage"] is None
