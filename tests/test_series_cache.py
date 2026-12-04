"""Cache de séries sem depender de servidor Redis ou transporte HTTP."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from redis.exceptions import ConnectionError

from candlelab.api import create_app
from candlelab.domain.errors import AppError
from candlelab.infrastructure.cache import CandleCache


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.ttls = {}

    def get(self, key):
        return self.values.get(key)

    def setex(self, key, ttl, value):
        self.values[key] = value
        self.ttls[key] = ttl


@pytest.fixture
def series_endpoint(settings, store):
    redis = MemoryRedis()
    cache = CandleCache(settings, redis)
    store.db.runs.insert_one(
        {"id": "run", "status": "completed", "published_attempt_id": "attempt"}
    )
    for attempt, value in (("attempt", "100"), ("old", "999")):
        for stamp in (1, 2, 3):
            store.db.series.insert_one(
                {
                    "run_id": "run",
                    "attempt_id": attempt,
                    "kind": "equity",
                    "open_time_ms": stamp,
                    "seq": stamp,
                    "point": {"open_time_ms": stamp, "equity": value},
                }
            )
    app = create_app(settings, store, binance=object(), cache=cache)
    endpoint = next(route.endpoint for route in app.routes if route.name == "series")
    store.page = Mock(wraps=store.page)

    def query(kind="equity", limit=2, cursor=None, time=(None, None)):
        return endpoint(
            "run", kind, SimpleNamespace(limit=limit, cursor=cursor), SimpleNamespace(value=time)
        )

    return query, redis, store


def test_repeated_series_reads_reuse_cache(series_endpoint, settings):
    query, redis, store = series_endpoint
    first = query()
    assert query() == first
    assert store.page.call_count == 1
    assert [point["equity"] for point in first["items"]] == ["100", "100"]
    assert first["next_cursor"]
    assert list(redis.ttls.values()) == [settings.cache_ttl]
    cached = json.loads(next(iter(redis.values.values())))
    assert cached == first
    assert all(set(point) == {"open_time_ms", "equity"} for point in cached["items"])


def test_series_cache_separates_filters_pages_and_attempts(series_endpoint):
    query, redis, store = series_endpoint
    first = query()
    assert len(query(cursor=first["next_cursor"])["items"]) == 1
    assert len(query(limit=1)["items"]) == 1
    assert query(time=(2, 3))["items"][0]["open_time_ms"] == 2
    assert query(kind="events")["items"] == []
    store.db.runs.update_one({"id": "run"}, {"$set": {"published_attempt_id": "old"}})
    assert query()["items"][0]["equity"] == "999"
    assert store.page.call_count == len(redis.values) == 6


@pytest.mark.parametrize("status", ["running", "queued", "failed", "deleting", None])
def test_cached_series_respect_run_state_and_deletion(series_endpoint, status):
    query, _, store = series_endpoint
    query()
    if status is None:
        store.db.runs.delete_one({"id": "run"})
    else:
        store.db.runs.update_one({"id": "run"}, {"$set": {"status": status}})
    with pytest.raises(AppError) as caught:
        query()
    assert caught.value.code == (
        "NOT_FOUND" if status in (None, "deleting") else "SERIES_UNAVAILABLE"
    )
    assert store.page.call_count == 1


@pytest.mark.parametrize("value", ["invalid-json", "[]", '{"items": {}}'])
def test_invalid_series_cache_falls_back(series_endpoint, value):
    query, redis, store = series_endpoint
    expected = query()
    redis.values[next(iter(redis.values))] = value
    assert query() == expected
    assert query() == expected
    assert store.page.call_count == 2


def test_series_reads_work_with_redis_down(series_endpoint):
    query, redis, store = series_endpoint
    redis.get = Mock(side_effect=ConnectionError("offline"))
    redis.setex = Mock(side_effect=ConnectionError("offline"))
    assert query() == query()
    assert store.page.call_count == 2


def test_cache_miss_after_eviction_reloads_series(series_endpoint):
    query, redis, store = series_endpoint
    expected = query()
    redis.values.clear()
    assert query() == expected
    assert store.page.call_count == 2
