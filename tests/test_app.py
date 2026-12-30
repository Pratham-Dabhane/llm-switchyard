from fastapi.testclient import TestClient

from app import app, mock_provider


client = TestClient(app)
VALID = {"messages": [{"role": "user", "content": "Hello"}]}


def check_id(response):
    assert response.json()["request_id"] == response.headers["X-Request-ID"]


def check_error(response, status=400, code="invalid_request"):
    assert response.status_code == status
    check_id(response)
    assert set(response.json()) in ({"request_id", "error"}, {"request_id", "error", "attempts"})
    assert set(response.json()["error"]) == {"code", "message", "retryable", "provider"}
    assert response.json()["error"]["code"] == code


def test_malformed_json():
    check_error(client.post("/v1/chat", content="{", headers={"Content-Type": "application/json"}))


def test_invalid_messages():
    for body in ({}, {"messages": []}, {"messages": [{"role": "assistant", "content": "Hi"}]}):
        check_error(client.post("/v1/chat", json=body))


def test_oversized_before_provider(monkeypatch):
    async def unexpected(request):
        raise AssertionError("Provider must not be called")

    monkeypatch.setattr(mock_provider, "complete", unexpected)
    check_error(client.post("/v1/chat", json={"messages": [{"role": "user", "content": "x" * 32001}]}))


def test_timeout():
    response = client.post("/v1/chat", json={**VALID, "provider": "mock", "model": "mock-timeout"})
    check_error(response, 504, "provider_timeout")
    assert response.json()["error"]["retryable"] is True
    assert response.json()["error"]["provider"] == "mock"


def test_success():
    response = client.post("/v1/chat", json={**VALID, "provider": "mock"})
    assert response.status_code == 200
    check_id(response)
    data = response.json()
    assert set(data) == {"request_id", "provider", "model", "content", "finish_reason", "usage", "latency_ms", "attempts"}
    assert data["provider"] == "mock"
    assert data["content"] == "This is a mock response."
    assert data["finish_reason"] == "stop"
    assert set(data["usage"]) == {"prompt_tokens", "completion_tokens", "total_tokens"}
    assert data["attempts"] == [{"provider": "mock", "status": "success"}]


def test_extra_fields_and_bounds():
    for changes in ({"stream": True}, {"temperature": 3}, {"max_tokens": 2049},
                    {"timeout_seconds": 61}, {"provider": "other"}):
        check_error(client.post("/v1/chat", json={**VALID, **changes}))
    check_error(client.post("/v1/chat", json={"messages": [{"role": "user", "content": "Hi", "extra": 1}]}))


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    check_id(response)
