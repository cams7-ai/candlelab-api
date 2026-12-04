import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from redis.exceptions import ConnectionError

from candlelab.application.service import Service
from candlelab.benchmark_workers import summarize
from candlelab.domain.analysis import AnalysisRequest
from candlelab.domain.errors import AppError
from candlelab.infrastructure.analysis_cache import AnalysisCache
from candlelab.infrastructure.run_metrics import RunMeasurements
from candlelab.infrastructure.store import now
from candlelab.schemas import RunRequest
from candlelab.worker import Worker


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.ttls = {}

    def get(self, key):
        return self.values.get(key)

    def setex(self, key, ttl, value):
        self.values[key] = value.decode() if isinstance(value, bytes) else value
        self.ttls[key] = ttl


@pytest.fixture
def prepared(settings, store, rows):
    service = Service(settings, store, None)
    dataset = service.upload(json.dumps(rows).encode(), "test.json", "BTCUSDT", "5m")
    session = store.create_session(
        {
            "dataset_id": dataset["id"],
            "name": "test",
            "initial_cash": "1000",
            "fee_rate": "0.001",
        }
    )
    return service, session, dataset


def request():
    return RunRequest(strategy_id="SMA_CROSS@1", parameters={"short_window": 2, "long_window": 3})


def analysis(period=2):
    return AnalysisRequest(
        indicators=[
            {
                "key": "average",
                "indicator_id": "SMA@1",
                "parameters": {"period": period},
            }
        ]
    )


def test_cancel_queued_job_is_idempotent_and_never_claimed(store, prepared):
    service, session, _ = prepared
    run = service.run(session["id"], request(), None)
    first = store.cancel_run(run["id"])
    assert first["status"] == "cancelled"
    assert store.cancel_run(run["id"])["cancelled_at"] == first["cancelled_at"]
    assert not Worker(store).once()
    store.delete_run(run["id"])
    with pytest.raises(AppError):
        store.run(run["id"])


def test_running_job_honors_cancellation_before_publication(store, prepared, monkeypatch):
    service, session, _ = prepared
    run = service.run(session["id"], request(), None)

    def cancelled(*args, heartbeat, **kwargs):
        store.cancel_run(run["id"])
        heartbeat()
        raise AssertionError("O motor deveria ter sido interrompido.")

    # Force the next periodic control check even when the fake engine finishes immediately.
    store.settings.cancel_check_seconds = 0
    monkeypatch.setattr("candlelab.worker.simulate", cancelled)
    assert Worker(store).once()
    result = store.run(run["id"])
    assert result["status"] == "cancelled"
    assert "published_attempt_id" not in result
    assert result["metrics"]["total_seconds"] >= 0
    assert not store.db.series.count_documents({"run_id": run["id"]})


def test_cancel_during_insert_fences_publication_and_cleans_partial_results(
    store, prepared, monkeypatch
):
    service, session, _ = prepared
    run = service.run(session["id"], request(), None)
    insert = store.db.series.insert_many

    def cancel_after_insert(docs):
        result = insert(docs)
        store.cancel_run(run["id"])
        return result

    monkeypatch.setattr(store.db.series, "insert_many", cancel_after_insert)
    assert Worker(store).once()
    state = store.run(run["id"])
    assert state["status"] == "cancelled"
    assert "published_attempt_id" not in state
    assert store.db.series.count_documents({"run_id": run["id"]}) == 0


def test_completed_job_cannot_be_cancelled(store, prepared):
    service, session, _ = prepared
    run = service.run(session["id"], request(), None)
    Worker(store).once()
    with pytest.raises(AppError) as caught:
        store.cancel_run(run["id"])
    assert caught.value.code == "RUN_NOT_CANCELLABLE"
    assert store.run(run["id"])["status"] == "completed"


def test_old_attempt_cannot_overwrite_new_metrics(store, prepared):
    service, session, _ = prepared
    run = service.run(session["id"], request(), None)
    old = store.claim()
    store.db.runs.update_one(
        {"id": run["id"]}, {"$set": {"lease_until": now() - timedelta(seconds=1)}}
    )
    current = store.claim()
    store.update_metrics(current, {"total_seconds": 2}, 12)
    store.update_metrics(old, {"total_seconds": 999}, 999)
    state = store.run(run["id"])
    assert state["metrics"] == {"total_seconds": 2}
    assert state["processed_candles"] == 12
    assert state["attempts"] == 2
    assert state["first_started_at"] == old["first_started_at"]


def test_lazy_reads_are_excluded_from_compute_time(monkeypatch):
    clock = SimpleNamespace(value=0)
    monkeypatch.setattr(
        "candlelab.infrastructure.run_metrics.time.perf_counter", lambda: clock.value
    )
    measurements = RunMeasurements({})

    def source():
        for value in range(3):
            clock.value += 2
            yield value

    with measurements.stage("compute_seconds"):
        for _ in measurements.candles(source(), lambda: None):
            clock.value += 3
    with measurements.stage("write_seconds"):
        clock.value += 4
    metrics = measurements.finish()
    assert metrics["read_seconds"] == 6
    assert metrics["compute_seconds"] == 9
    assert metrics["write_seconds"] == 4
    assert metrics["total_seconds"] == 19
    assert metrics["candles_read"] == 3


def test_worker_persists_metrics_and_completion_fields(store, prepared):
    service, session, dataset = prepared
    run = service.run(session["id"], request(), None)
    Worker(store).once()
    result = store.run(run["id"])
    assert result["worker_id"]
    assert result["started_at"] and result["first_started_at"] and result["completed_at"]
    assert result["processed_candles"] == dataset["candle_count"]
    assert result["metrics"]["candles_read"] == dataset["candle_count"]
    assert result["metrics"]["read_seconds"] > 0
    assert result["metrics"]["compute_seconds"] > 0
    assert result["metrics"]["write_seconds"] > 0
    assert result["metrics"]["worker_peak_rss_mb"] > 0


def test_analysis_cache_reuses_exact_decimal_results_across_jobs(
    settings, store, prepared, monkeypatch
):
    service, session, dataset = prepared
    redis = MemoryRedis()
    cache = AnalysisCache(settings, redis)
    first = service.analyze(session["id"], analysis(), None)
    Worker(store, cache).once()
    points = list(store.db.series.find({"run_id": first["id"], "kind": "indicators"}))
    expected = [point["point"] for point in points]
    second = service.analyze(session["id"], analysis(), None)
    monkeypatch.setattr(
        store, "candles", Mock(side_effect=AssertionError("Cache deveria evitar leitura"))
    )
    Worker(store, cache).once()
    completed = store.run(second["id"])
    assert completed["status"] == "completed"
    assert completed["metrics"]["analysis_cache_hit"]
    assert completed["metrics"]["candles_read"] == 0
    assert completed["metrics"]["compute_seconds"] == 0
    actual = [
        point["point"]
        for point in store.db.series.find({"run_id": second["id"], "kind": "indicators"})
    ]
    assert actual == expected
    assert len(actual) == dataset["candle_count"]
    assert list(redis.ttls.values()) == [settings.cache_ttl]


def test_analysis_cache_key_changes_with_data_parameters_and_code(settings, prepared, monkeypatch):
    service, session, dataset = prepared
    cache = AnalysisCache(settings, MemoryRedis())
    job = service.analyze(session["id"], analysis(), None)
    changed = service.analyze(session["id"], analysis(3), None)
    original = cache.key(job, dataset)
    assert cache.key(changed, dataset) != original
    assert cache.key(job, {**dataset, "content_hash": "other"}) != original
    monkeypatch.setattr(
        "candlelab.infrastructure.analysis_cache.calculation_version", lambda: "new-code"
    )
    assert cache.key(job, dataset) != original


@pytest.mark.parametrize("value", ["invalid-json", "[]", '{"summary": 0}', '{"indicators": []}'])
def test_invalid_analysis_cache_falls_back(settings, value):
    redis = MemoryRedis()
    redis.values["key"] = value
    assert AnalysisCache(settings, redis).get("key", 12) is None


def test_redis_failure_does_not_prevent_analysis(settings, store, prepared):
    service, session, _ = prepared
    redis = Mock()
    redis.get.side_effect = ConnectionError("offline")
    cache = AnalysisCache(settings, redis)
    job = service.analyze(session["id"], analysis(), None)
    Worker(store, cache).once()
    assert store.run(job["id"])["status"] == "completed"
    redis.setex.assert_not_called()


def test_analysis_cache_respects_payload_size_limit(settings, store, prepared):
    service, session, _ = prepared
    redis = MemoryRedis()
    cache = AnalysisCache(settings.model_copy(update={"analysis_cache_max_bytes": 32}), redis)
    service.analyze(session["id"], analysis(), None)
    assert Worker(store, cache).once()
    assert not redis.values


def test_fifo_claims_oldest_creation_time(store, prepared):
    service, session, _ = prepared
    first = service.run(session["id"], request(), None)
    second = service.run(session["id"], request(), None)
    store.db.runs.update_one(
        {"id": second["id"]}, {"$set": {"created_at": (now() - timedelta(days=1)).isoformat()}}
    )
    assert store.claim()["id"] == second["id"]
    assert store.claim()["id"] == first["id"]


def test_queue_statistics_come_from_mongodb(store):
    current = now()
    for identifier, status, worker, lease in [
        ("q", "queued", None, None),
        ("r", "running", "one", current + timedelta(seconds=20)),
        ("e", "running", "old", current - timedelta(seconds=20)),
        ("c", "cancelled", None, None),
    ]:
        store.db.runs.insert_one(
            {
                "id": identifier,
                "status": status,
                "worker_id": worker,
                "lease_until": lease,
                "created_at": (current - timedelta(seconds=10)).isoformat(),
            }
        )
    store.db.runs.insert_one(
        {"id": "done", "status": "completed", "metrics": {"compute_seconds": 3}}
    )
    stats = store.worker_queue_stats()
    assert stats["counts"] == {
        "queued": 1,
        "running": 2,
        "completed": 1,
        "failed": 0,
        "cancelled": 1,
    }
    assert stats["expired_leases"] == 1
    assert stats["active_workers"] == 1
    assert stats["oldest_queued_seconds"] >= 10
    assert stats["average_completed_metrics"]["compute_seconds"] == 3
    assert stats["average_completed_metrics"]["read_seconds"] is None


def test_benchmark_prefers_fewer_workers_within_five_percent_of_best():
    cases = [
        {"workers": 1, "jobs_per_second": 1, "sum_worker_peak_rss_mb": 50},
        {"workers": 2, "jobs_per_second": 2, "sum_worker_peak_rss_mb": 100},
        {"workers": 4, "jobs_per_second": 2.04, "sum_worker_peak_rss_mb": 200},
    ]
    report = summarize(cases)
    assert report["recommended_workers"] == 2
    assert len(report["medians"]) == 3


def test_http_cancel_and_queue_stats(client, store, prepared):
    service, session, _ = prepared
    run = service.run(session["id"], request(), None)
    path = f"/api/v1/runs/{run['id']}"
    response = client.post(path + "/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert client.post(path + "/cancel").status_code == 200
    assert client.get(path).json()["cancelled_at"]
    assert client.get(path + "/series", params={"kind": "indicators"}).status_code == 409
    stats = client.get("/api/v1/worker-queue")
    assert stats.status_code == 200
    assert stats.json()["counts"]["cancelled"] == 1
    assert client.post("/api/v1/runs/missing/cancel").status_code == 404
    assert client.delete(path).status_code == 204


def test_http_exposes_metrics_and_preserves_completed_job(client, store, prepared):
    service, session, dataset = prepared
    run = service.run(session["id"], request(), None)
    Worker(store).once()
    path = f"/api/v1/runs/{run['id']}"
    response = client.get(path)
    assert response.status_code == 200
    result = response.json()
    assert result["metrics"]["candles_read"] == dataset["candle_count"]
    assert result["processed_candles"] == dataset["candle_count"]
    assert result["worker_id"] and result["attempts"] == 1
    assert client.post(path + "/cancel").status_code == 409
    assert client.get("/api/v1/worker-queue").json()["counts"]["completed"] == 1


@pytest.mark.integration
def test_analysis_cache_with_real_redis(settings):
    import os
    from uuid import uuid4

    from candlelab.domain.analysis import simulate_analysis
    from test_tutorial import candles

    url = os.getenv("CANDLELAB_TEST_REDIS_URL")
    if not url:
        pytest.skip("CANDLELAB_TEST_REDIS_URL não configurada.")
    config = settings.model_copy(update={"analysis_cache_enabled": True, "redis_url": url})
    cache = AnalysisCache(config)
    key = "candlelab:test:analysis:" + uuid4().hex
    result = simulate_analysis(candles(range(100, 112)), analysis().model_dump())
    try:
        cache.client.ping()
        cache.put(key, result)
        assert cache.get(key, 12) == result
        assert 0 < cache.client.ttl(key) <= config.cache_ttl
        cache.client.set(key, "invalid-json")
        assert cache.get(key, 12) is None
    finally:
        cache.client.delete(key)
        cache.close()
