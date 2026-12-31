import asyncio
import json
import logging
import os
import time
import uuid
from typing import Literal

from dotenv import dotenv_values
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from providers import GeminiProvider, MockProvider, OpenAICompatibleProvider, Usage
from router import Attempt, FailedAttempt, RoutingError, route
from stats import PROVIDERS, CounterStore, RedisCounterStore, empty_stats
from pydantic import BaseModel, ConfigDict, Field, model_validator

logger = logging.getLogger("chat")
logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


def log(event: str, **fields: object) -> None:
    logger.info(json.dumps({"event": event, **fields}))


config = dotenv_values(".env")


def setting(name: str) -> str | None:
    value = os.environ.get(name) or config.get(name)
    if not value:
        log("config_missing", variable=name)
    return value


gemini_provider = GeminiProvider(setting("GEMINI_API_KEY"), setting("GEMINI_MODEL"))
groq_provider = OpenAICompatibleProvider(
    "groq", "https://api.groq.com/openai/v1", setting("GROQ_API_KEY"), setting("GROQ_MODEL")
)
zai_provider = OpenAICompatibleProvider(
    "zai", "https://api.z.ai/api/paas/v4", setting("ZAI_API_KEY"), setting("ZAI_MODEL")
)
mock_provider = MockProvider()
redis_url = os.environ.get("REDIS_URL") or config.get("REDIS_URL") or "redis://localhost:6379/0"
counter_store: CounterStore = RedisCounterStore(redis_url)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def stats_warning() -> None:
    logger.warning(json.dumps({"event": "stats_unavailable"}))


async def record_attempt(provider: str, code: str | None, latency_ms: int) -> None:
    try:
        await asyncio.wait_for(counter_store.record(provider, code, latency_ms), timeout=0.7)
    except Exception:
        stats_warning()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Message(StrictModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(StrictModel):
    messages: list[Message] = Field(min_length=1)
    provider: Literal["auto", "mock", "gemini", "groq", "zai"] = "auto"
    model: str | None = None
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_tokens: int = Field(default=512, ge=1, le=2048)
    timeout_seconds: float = Field(default=30, gt=0, le=60)

    @model_validator(mode="after")
    def validate_messages(self):
        if self.messages[-1].role != "user":
            raise ValueError("Last role must be user")
        if sum(len(message.content) for message in self.messages) > 32_000:
            raise ValueError("Content exceeds limit")
        return self


class ChatResponse(BaseModel):
    request_id: str
    provider: str
    model: str
    content: str
    finish_reason: str
    usage: Usage | None
    latency_ms: int
    attempts: list[Attempt]


ERRORS = {
    "invalid_request": (400, "Invalid request.", False),
    "provider_auth_error": (502, "Provider authentication failed.", False),
    "provider_rate_limited": (429, "Provider rate limited.", True),
    "provider_timeout": (504, "Provider timed out.", True),
    "provider_error": (502, "Provider failed.", True),
    "content_blocked": (422, "Content blocked.", False),
    "all_providers_failed": (502, "All providers failed.", True),
    "internal_error": (500, "Internal error.", False),
}


def error_response(request: Request, code: str, provider: str | None = None,
                   retryable_override: bool | None = None, attempts: list[Attempt] | None = None):
    status, message, retryable = ERRORS[code]
    return JSONResponse(
        status_code=status,
        content={
            "request_id": request.state.request_id,
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable if retryable_override is None else retryable_override,
                "provider": provider,
            },
            **({"attempts": [a.model_dump() for a in attempts]} if attempts is not None else {}),
        },
    )


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = str(uuid.uuid4())
    start = time.monotonic()
    try:
        response = await call_next(request)
    except Exception:
        response = error_response(request, "internal_error")
    response.headers["X-Request-ID"] = request.state.request_id
    log("request_complete", request_id=request.state.request_id,
        status=response.status_code, latency_ms=int((time.monotonic() - start) * 1000))
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return error_response(request, "invalid_request", attempts=[
        FailedAttempt(provider="gateway", error_code="invalid_request")
    ])


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return error_response(request, "invalid_request")


@app.get("/health")
async def health(request: Request):
    return {"request_id": request.state.request_id, "status": "ok"}


@app.get("/stats")
async def stats(request: Request):
    try:
        providers = await asyncio.wait_for(counter_store.snapshot(), timeout=0.7)
        available = True
    except Exception:
        stats_warning()
        providers = {name: empty_stats() for name in PROVIDERS}
        available = False
    return {"request_id": request.state.request_id, "available": available, "providers": providers}


@app.post("/v1/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request):
    start = time.monotonic()
    providers = {"gemini": gemini_provider, "groq": groq_provider,
                 "zai": zai_provider, "mock": mock_provider}
    try:
        provider_name, result, attempts = await route(body, body.provider, providers, record_attempt)
    except RoutingError as exc:
        error = exc.error
        return error_response(request, error.code, error.provider, error.retryable, exc.attempts)
    return ChatResponse(
        request_id=request.state.request_id,
        provider=provider_name,
        model=result.model,
        content=result.content,
        finish_reason=result.finish_reason,
        usage=result.usage,
        latency_ms=int((time.monotonic() - start) * 1000),
        attempts=attempts,
    )
