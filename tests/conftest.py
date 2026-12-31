from copy import deepcopy

import pytest

import app as app_module
from stats import PROVIDERS, empty_stats


class FakeCounterStore:
    def __init__(self):
        self.data = {name: empty_stats() for name in PROVIDERS}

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

    async def snapshot(self):
        return deepcopy(self.data)


@pytest.fixture(autouse=True)
def counter_store(monkeypatch):
    store = FakeCounterStore()
    monkeypatch.setattr(app_module, "counter_store", store)
    return store
