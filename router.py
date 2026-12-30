import asyncio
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


async def route(request: RequestLike, selection: str, providers: dict[str, Provider]
                ) -> tuple[str, ProviderResult, list[Attempt]]:
    attempts: list[Attempt] = []
    for name in AUTO_ORDER if selection == "auto" else (selection,):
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
            attempts.append(SuccessAttempt(provider=name))
            return name, result, attempts
        attempts.append(FailedAttempt(provider=name, error_code=error.code))
        if selection != "auto" or error.code not in FALLBACK_CODES:
            raise RoutingError(error, attempts)
    raise RoutingError(ProviderError("all_providers_failed", True, None), attempts)
