from typing import Protocol

from redis.asyncio import Redis

PROVIDERS = ("gemini", "groq", "zai", "mock")


def empty_stats() -> dict:
    return {"requests": 0, "successes": 0, "failures": {},
            "latency_total_ms": 0, "latency_count": 0}


class CounterStore(Protocol):
    async def record(self, provider: str, error_code: str | None, latency_ms: int) -> None: ...
    async def snapshot(self) -> dict: ...


class RedisCounterStore:
    def __init__(self, url: str):
        self.url = url
        self.client: Redis | None = None

    def connection(self) -> Redis:
        if self.client is None:
            self.client = Redis.from_url(self.url, decode_responses=True,
                                         socket_connect_timeout=0.5, socket_timeout=0.5)
        return self.client

    async def record(self, provider: str, error_code: str | None, latency_ms: int) -> None:
        prefix = f"stats:{provider}:"
        async with self.connection().pipeline(transaction=True) as pipe:
            pipe.incr(prefix + "requests")
            pipe.incr(prefix + (f"failures:{error_code}" if error_code else "successes"))
            pipe.incrby(prefix + "latency_total_ms", latency_ms)
            pipe.incr(prefix + "latency_count")
            await pipe.execute()

    async def snapshot(self) -> dict:
        client = self.connection()
        result = {name: empty_stats() for name in PROVIDERS}
        # The gateway emits a fixed set of error codes.
        codes = ("provider_auth_error", "provider_rate_limited", "provider_timeout",
                 "provider_error", "content_blocked", "invalid_request")
        for name in PROVIDERS:
            prefix = f"stats:{name}:"
            fields = ["requests", "successes", "latency_total_ms", "latency_count"]
            keys = [prefix + field for field in fields]
            keys.extend(prefix + "failures:" + code for code in codes)
            values = [int(value or 0) for value in await client.mget(keys)]
            result[name].update(zip(fields, values[:len(fields)]))
            result[name]["failures"] = {code: value for code, value in zip(codes, values[len(fields):]) if value}
        return result
