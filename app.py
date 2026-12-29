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
from providers import GeminiProvider, MockProvider, Provider, ProviderError, Usage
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
mock_provider = MockProvider()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Message(StrictModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(StrictModel):
    messages: list[Message] = Field(min_length=1)
    provider: Literal["auto", "mock", "gemini"] = "auto"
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


class Attempt(BaseModel):
    provider: str
    status: Literal["success"]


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
                   retryable_override: bool | None = None):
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
    return error_response(request, "invalid_request")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return error_response(request, "invalid_request")


@app.get("/health")
async def health(request: Request):
    return {"request_id": request.state.request_id, "status": "ok"}


@app.post("/v1/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request):
    provider_name = "gemini" if body.provider == "gemini" else "mock"
    provider: Provider = gemini_provider if provider_name == "gemini" else mock_provider
    try:
        result = await asyncio.wait_for(provider.complete(body), body.timeout_seconds)
    except ProviderError as exc:
        return error_response(request, exc.code, exc.provider, exc.retryable)
    except TimeoutError:
        return error_response(request, "provider_timeout", provider_name)
    except Exception:
        return error_response(request, "provider_error", provider_name)
    return ChatResponse(
        request_id=request.state.request_id,
        provider=provider_name,
        model=result.model,
        content=result.content,
        finish_reason=result.finish_reason,
        usage=result.usage,
        latency_ms=result.latency_ms,
        attempts=[Attempt(provider=provider_name, status="success")],
    )
