import json
import math
import time
from typing import Protocol

from redis.asyncio import Redis

PROVIDERS = ("gemini", "groq", "zai", "mock")
# D7: health is computed over the last 100 attempts per provider.
HEALTH_WINDOW = 100


def empty_health() -> dict:
    return {"attempts_in_window": 0, "success_rate": None,
            "p50_latency_ms": None, "p95_latency_ms": None, "error_counts": {}}


def empty_stats() -> dict:
    return {"requests": 0, "successes": 0, "failures": {},
            "latency_total_ms": 0, "latency_count": 0, **empty_health()}


def _nearest_rank(sorted_values: list[int], percentile: int) -> int:
    rank = math.ceil(percentile / 100 * len(sorted_values))
    return sorted_values[max(rank, 1) - 1]


def health_summary(records: list[dict]) -> dict:
    """Success rate + p50/p95 latency over one provider's attempt window."""
    if not records:
        return empty_health()
    latencies = sorted(int(record["latency_ms"]) for record in records)
    successes = sum(1 for record in records if record["ok"])
    error_counts: dict[str, int] = {}
    for record in records:
        if not record["ok"] and record.get("error_class"):
            code = record["error_class"]
            error_counts[code] = error_counts.get(code, 0) + 1
    return {
        "attempts_in_window": len(records),
        "success_rate": successes / len(records),
        "p50_latency_ms": _nearest_rank(latencies, 50),
        "p95_latency_ms": _nearest_rank(latencies, 95),
        "error_counts": error_counts,
    }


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
        attempt = {"ts": time.time(), "ok": error_code is None,
                   "error_class": error_code, "latency_ms": latency_ms}
        async with self.connection().pipeline(transaction=True) as pipe:
            pipe.incr(prefix + "requests")
            pipe.incr(prefix + (f"failures:{error_code}" if error_code else "successes"))
            pipe.incrby(prefix + "latency_total_ms", latency_ms)
            pipe.incr(prefix + "latency_count")
            pipe.lpush(f"health:{provider}:attempts", json.dumps(attempt))
            pipe.ltrim(f"health:{provider}:attempts", 0, HEALTH_WINDOW - 1)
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
            raw_attempts = await client.lrange(f"health:{name}:attempts", 0, HEALTH_WINDOW - 1)
            records = []
            for raw in raw_attempts:
                try:
                    records.append(json.loads(raw))
                except (TypeError, ValueError):
                    continue  # skip a corrupt record, never fail /stats over it
            result[name].update(health_summary(records))
        return result
