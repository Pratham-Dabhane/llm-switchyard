from copy import deepcopy

import pytest

import app as app_module
from stats import HEALTH_WINDOW, PROVIDERS, empty_stats, health_summary


class FakeCounterStore:
    """Mirrors RedisCounterStore: Week 1 counters + last-100 health window."""

    def __init__(self):
        self.data = {name: empty_stats() for name in PROVIDERS}
        self.attempts = {name: [] for name in PROVIDERS}

    async def record(self, provider, error_code, latency_ms):
        item = self.data[provider]
        item["requests"] += 1
        if error_code:
            failures = item["failures"]
            failures[error_code] = failures.get(error_code, 0) + 1
        else:
            item["successes"] += 1
        item["latency_total_ms"] += latency_ms
        item["latency_count"] += 1
        window = self.attempts[provider]
        window.insert(0, {"ts": 0, "ok": error_code is None,
                          "error_class": error_code, "latency_ms": latency_ms})
        del window[HEALTH_WINDOW:]

    async def snapshot(self):
        result = deepcopy(self.data)
        for name in PROVIDERS:
            result[name].update(health_summary(self.attempts[name]))
        return result


@pytest.fixture(autouse=True)
def counter_store(monkeypatch):
    store = FakeCounterStore()
    monkeypatch.setattr(app_module, "counter_store", store)
    return store
