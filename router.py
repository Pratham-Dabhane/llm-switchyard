import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Literal

from pydantic import BaseModel

from providers import Provider, ProviderError, ProviderResult, RequestLike


class SuccessAttempt(BaseModel):
    provider: str
    status: Literal["success"] = "success"


class FailedAttempt(BaseModel):
    provider: str
    status: Literal["failed"] = "failed"
    error_code: str


Attempt = SuccessAttempt | FailedAttempt
FALLBACK_CODES = {
    "provider_auth_error", "provider_rate_limited", "provider_timeout",
    "provider_error", "content_blocked",
}
AUTO_ORDER = ("gemini", "groq", "zai")


class RoutingError(Exception):
    def __init__(self, error: ProviderError, attempts: list[Attempt]):
        super().__init__(error.code)
        self.error = error
        self.attempts = attempts


async def route(request: RequestLike, selection: str, providers: dict[str, Provider],
                record: Callable[[str, str | None, int], Awaitable[None]] | None = None
                ) -> tuple[str, ProviderResult, list[Attempt]]:
    attempts: list[Attempt] = []
    for name in AUTO_ORDER if selection == "auto" else (selection,):
        start = time.monotonic()
        try:
            result = await asyncio.wait_for(providers[name].complete(request), request.timeout_seconds)
            if not result.content.strip():
                raise ProviderError("provider_error", True, name)
        except ProviderError as exc:
            error = exc
        except TimeoutError:
            error = ProviderError("provider_timeout", True, name)
        except Exception:
            error = ProviderError("provider_error", True, name)
        else:
            if record:
                await record(name, None, int((time.monotonic() - start) * 1000))
            attempts.append(SuccessAttempt(provider=name))
            return name, result, attempts
        if record:
            await record(name, error.code, int((time.monotonic() - start) * 1000))
        attempts.append(FailedAttempt(provider=name, error_code=error.code))
        if selection != "auto" or error.code not in FALLBACK_CODES:
            raise RoutingError(error, attempts)
    raise RoutingError(ProviderError("all_providers_failed", True, None), attempts)
