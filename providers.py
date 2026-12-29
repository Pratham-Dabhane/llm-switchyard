import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import httpx
from pydantic import BaseModel


class Usage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass
class ProviderResult:
    content: str
    model: str
    finish_reason: str
    usage: Usage | None
    latency_ms: int


class ProviderError(Exception):
    def __init__(self, code: str, retryable: bool, provider: str):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.provider = provider


class MessageLike(Protocol):
    role: str
    content: str


class RequestLike(Protocol):
    messages: Sequence[MessageLike]
    model: str | None
    temperature: float
    max_tokens: int
    timeout_seconds: float


class Provider(Protocol):
    async def complete(self, request: RequestLike) -> ProviderResult: ...


class MockProvider:
    async def complete(self, request: RequestLike) -> ProviderResult:
        if request.model == "mock-timeout":
            raise ProviderError("provider_timeout", True, "mock")
        return ProviderResult(
            "This is a mock response.", request.model or "mock-v1", "stop",
            Usage(prompt_tokens=0, completion_tokens=0, total_tokens=0), 0,
        )


class GeminiProvider:
    def __init__(self, api_key: str | None, model: str | None, transport=None):
        self.api_key = api_key
        self.model = model
        self.transport = transport

    def error(self, code: str, retryable: bool = False) -> ProviderError:
        return ProviderError(code, retryable, "gemini")

    def payload(self, request: RequestLike) -> dict:
        system = [{"text": m.content} for m in request.messages if m.role == "system"]
        contents = [
            {"role": "model" if m.role == "assistant" else "user",
             "parts": [{"text": m.content}]}
            for m in request.messages if m.role != "system"
        ]
        data = {"contents": contents, "generationConfig": {
            "temperature": request.temperature, "maxOutputTokens": request.max_tokens,
        }}
        if system:
            data["systemInstruction"] = {"parts": system}
        return data

    async def complete(self, request: RequestLike) -> ProviderResult:
        if not self.api_key:
            raise self.error("provider_auth_error")
        if not self.model:
            raise self.error("provider_error")
        start = time.monotonic()
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=request.timeout_seconds) as client:
                response = await client.post(
                    url, headers={"x-goog-api-key": self.api_key}, json=self.payload(request)
                )
        except httpx.TimeoutException:
            raise self.error("provider_timeout", True) from None
        except httpx.HTTPError:
            raise self.error("provider_error", True) from None

        if response.status_code in (401, 403):
            raise self.error("provider_auth_error")
        if response.status_code == 429:
            raise self.error("provider_rate_limited", True)
        if not response.is_success:
            raise self.error("provider_error", response.status_code >= 500)
        try:
            data = response.json()
            candidates = data.get("candidates") or []
            if not candidates:
                if (data.get("promptFeedback") or {}).get("blockReason"):
                    raise self.error("content_blocked")
                raise self.error("provider_error", True)
            candidate = candidates[0]
            reason = candidate.get("finishReason", "")
            if reason == "SAFETY":
                raise self.error("content_blocked")
            parts = (candidate.get("content") or {}).get("parts") or []
            content = "".join(part["text"] for part in parts if "text" in part)
            metadata = data.get("usageMetadata")
            usage = None if metadata is None else Usage(
                prompt_tokens=metadata.get("promptTokenCount", 0),
                completion_tokens=metadata.get("candidatesTokenCount", 0),
                total_tokens=metadata.get("totalTokenCount", 0),
            )
            return ProviderResult(
                content, self.model, {"STOP": "stop", "MAX_TOKENS": "length"}.get(reason, "other"),
                usage, int((time.monotonic() - start) * 1000),
            )
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            raise self.error("provider_error", True) from None
