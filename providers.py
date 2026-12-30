import asyncio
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
    def __init__(self, code: str, retryable: bool, provider: str | None):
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

    @staticmethod
    def is_auth_error(response: httpx.Response) -> bool:
        try:
            error = response.json().get("error") or {}
            if error.get("status") in ("UNAUTHENTICATED", "PERMISSION_DENIED"):
                return True
            reasons = {"API_KEY_INVALID", "API_KEY_EXPIRED", "CREDENTIALS_INVALID",
                       "ACCESS_TOKEN_EXPIRED", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}
            return any(isinstance(detail, dict) and detail.get("reason") in reasons
                       for detail in error.get("details", []) or [])
        except (ValueError, TypeError, AttributeError):
            return False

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
        if response.status_code == 400:
            if self.is_auth_error(response):
                raise self.error("provider_auth_error")
            raise self.error("provider_error", True)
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


class OpenAICompatibleProvider:
    def __init__(self, name: str, base_url: str, api_key: str | None,
                 model: str | None, transport=None):
        self.name = name
        self.base_url = base_url
        self.api_key = api_key
        self.model = model
        self.transport = transport
        self.lock = asyncio.Lock() if name == "zai" else None

    def error(self, code: str, retryable: bool = False) -> ProviderError:
        return ProviderError(code, retryable, self.name)

    def payload(self, request: RequestLike) -> dict:
        body = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if self.name == "zai":
            body["thinking"] = {"type": "disabled"}
        elif self.name == "groq":
            body.update(reasoning_effort="low", include_reasoning=False)
        return body

    async def complete(self, request: RequestLike) -> ProviderResult:
        if self.lock is not None:
            async with self.lock:
                return await self.call(request)
        return await self.call(request)

    async def call(self, request: RequestLike) -> ProviderResult:
        if not self.api_key:
            raise self.error("provider_auth_error")
        if not self.model:
            raise self.error("provider_error")
        start = time.monotonic()
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=request.timeout_seconds) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=self.payload(request),
                )
        except httpx.TimeoutException:
            raise self.error("provider_timeout", True) from None
        except httpx.HTTPError:
            raise self.error("provider_error", True) from None
        if response.status_code in (401, 403):
            raise self.error("provider_auth_error")
        if response.status_code == 429:
            raise self.error("provider_rate_limited", True)
        if response.status_code == 400:
            raise self.error("provider_error", True)
        if not response.is_success:
            raise self.error("provider_error", response.status_code >= 500)
        try:
            data = response.json()
            choice = data["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str):
                raise ValueError
            if choice.get("finish_reason") == "content_filter":
                raise self.error("content_blocked")
            metadata = data.get("usage")
            usage = None if metadata is None else Usage(
                prompt_tokens=metadata.get("prompt_tokens", 0),
                completion_tokens=metadata.get("completion_tokens", 0),
                total_tokens=metadata.get("total_tokens", 0),
            )
            return ProviderResult(content, self.model, choice.get("finish_reason") or "other",
                                  usage, int((time.monotonic() - start) * 1000))
        except (ValueError, TypeError, AttributeError, KeyError, IndexError):
            raise self.error("provider_error", True) from None
