"""Notificações são dispensáveis: o MongoDB mantém posse e recuperação."""

import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from redis.exceptions import ConnectionError

from candlelab.application.service import Service
from candlelab.domain.errors import AppError
from candlelab.infrastructure.job_queue import JobQueue
from candlelab.schemas import RunRequest
from candlelab.worker import Worker, run_loop


def test_notification_is_atomic_and_bounded(settings):
    redis = MagicMock()
    pipe = redis.pipeline.return_value.__enter__.return_value
    queue = JobQueue(settings, redis)
    queue.notify("run")
    pipe.lpush.assert_called_once_with(queue.key, "run")
    pipe.ltrim.assert_called_once_with(queue.key, 0, 999)
    pipe.execute.assert_called_once_with()


def test_queue_namespace_isolates_databases(settings):
    first = JobQueue(settings, Mock())
    second = JobQueue(settings.model_copy(update={"mongo_database": "other"}), Mock())
    assert first.key != second.key


def test_wait_wakes_on_notification(settings):
    redis = Mock()
    redis.blpop.return_value = ("queue", "run")
    queue = JobQueue(settings, redis)
    queue.wait(threading.Event())
    assert redis.blpop.call_count == 1
    assert 0 < redis.blpop.call_args.kwargs["timeout"] <= 1


def test_wait_periodically_reconciles_mongo(settings, monkeypatch):
    redis = Mock()
    redis.blpop.return_value = None
    queue = JobQueue(settings, redis)
    monkeypatch.setattr(
        "candlelab.infrastructure.job_queue.time.monotonic", Mock(side_effect=[0, 0, 11])
    )
    queue.wait(threading.Event())
    assert redis.blpop.call_count == 1


def test_wait_stops_without_contacting_redis(settings):
    redis = Mock()
    queue = JobQueue(settings, redis)
    stop = threading.Event()
    stop.set()
    queue.wait(stop)
    redis.blpop.assert_not_called()


def test_queue_failure_falls_back_and_recovers(settings, caplog):
    redis = Mock()
    redis.blpop.side_effect = ConnectionError("offline")
    queue = JobQueue(settings, redis)
    stop = Mock()
    stop.is_set.return_value = False
    queue.wait(stop)
    queue.wait(stop)
    assert stop.wait.call_count == 2
    stop.wait.assert_called_with(settings.poll_seconds)
    assert caplog.text.count("Fila Redis indisponível") == 1
    redis.blpop.side_effect = None
    redis.blpop.return_value = (queue.key, "run")
    queue.wait(stop)
    assert not queue.unavailable


def test_disabled_queue_preserves_polling(settings):
    queue = JobQueue(settings)
    stop = Mock()
    queue.notify("run")
    queue.wait(stop)
    stop.wait.assert_called_once_with(settings.poll_seconds)
    queue.close()


def test_service_notifies_after_commit_and_worker_ignores_duplicates(settings, store, rows):
    redis = Mock()
    queue = JobQueue(settings, redis)
    notifications = []

    def notified(run_id):
        assert store.run(run_id)["status"] == "queued"
        notifications.append(run_id)

    queue.notify = notified
    service = Service(settings, store, None, queue=queue)
    dataset = service.upload(json.dumps(rows).encode(), "test.json", "BTCUSDT", "5m")
    session = store.create_session(
        {"dataset_id": dataset["id"], "name": "test", "initial_cash": "1000", "fee_rate": "0.001"}
    )
    request = RunRequest(
        strategy_id="SMA_CROSS@1", parameters={"short_window": 2, "long_window": 3}
    )
    run = service.run(session["id"], request, "key")
    assert service.run(session["id"], request, "key")["id"] == run["id"]
    assert notifications == [run["id"], run["id"]]
    worker = Worker(store)
    assert worker.once()
    assert not worker.once()
    assert store.run(run["id"])["status"] == "completed"
    service.run(session["id"], request, "key")
    assert len(notifications) == 2


def test_notification_failure_does_not_lose_committed_job(settings, store, rows):
    redis = Mock()
    redis.pipeline.side_effect = ConnectionError("offline")
    service = Service(settings, store, None, queue=JobQueue(settings, redis))
    dataset = service.upload(json.dumps(rows).encode(), "test.json", "BTCUSDT", "5m")
    session = store.create_session(
        {"dataset_id": dataset["id"], "name": "test", "initial_cash": "1000", "fee_rate": "0.001"}
    )
    run = service.run(
        session["id"],
        RunRequest(strategy_id="SMA_CROSS@1", parameters={"short_window": 2, "long_window": 3}),
        None,
    )
    assert run["status"] == "queued"
    assert Worker(store).once()
    assert store.run(run["id"])["status"] == "completed"


def test_failed_creation_sends_no_notification(settings):
    store, queue = Mock(), Mock()
    store.create_run.side_effect = AppError("INVALID", "invalid", status=422)
    service = Service(settings, store, None, queue=queue)
    with pytest.raises(AppError):
        service._enqueue("session")
    queue.notify.assert_not_called()


def test_worker_drains_mongo_before_waiting_and_rechecks_after_wake():
    stop, queue = threading.Event(), Mock()
    worker = SimpleNamespace(once=Mock(side_effect=[True, True, False, True, False]))

    def wake(event):
        if queue.wait.call_count == 2:
            event.set()

    queue.wait.side_effect = wake
    run_loop(worker, queue, stop)
    assert worker.once.call_count == 5
    assert queue.wait.call_count == 2


def test_analysis_and_quarterly_jobs_notify(settings, store, rows):
    from candlelab.application.quarterly import create_quarterly
    from candlelab.domain.analysis import AnalysisRequest

    queue = Mock()
    service = Service(settings, store, None, queue=queue)
    dataset = service.upload(json.dumps(rows).encode(), "test.json", "BTCUSDT", "5m")
    session = store.create_session(
        {"dataset_id": dataset["id"], "name": "test", "initial_cash": "1000", "fee_rate": "0.001"}
    )
    analysis = service.analyze(
        session["id"],
        AnalysisRequest(
            indicators=[{"key": "average", "indicator_id": "SMA@1", "parameters": {"period": 2}}]
        ),
        None,
    )
    result = create_quarterly(
        service,
        session["id"],
        RunRequest(strategy_id="SMA_CROSS@1", parameters={"short_window": 2, "long_window": 3}),
        "quarters",
    )
    expected = {analysis["id"], *(item["run"]["id"] for item in result["items"])}
    assert {call.args[0] for call in queue.notify.call_args_list} == expected
    assert queue.notify.call_count == len(expected)


def test_worker_recovers_expired_lease_without_notification(settings, store, rows):
    from datetime import timedelta

    from candlelab.infrastructure.store import now

    service = Service(settings, store, None)
    dataset = service.upload(json.dumps(rows).encode(), "test.json", "BTCUSDT", "5m")
    session = store.create_session(
        {"dataset_id": dataset["id"], "name": "test", "initial_cash": "1000", "fee_rate": "0.001"}
    )
    run = service.run(
        session["id"],
        RunRequest(strategy_id="SMA_CROSS@1", parameters={"short_window": 2, "long_window": 3}),
        None,
    )
    old = store.claim()
    store.db.runs.update_one(
        {"id": run["id"]}, {"$set": {"lease_until": now() - timedelta(seconds=1)}}
    )
    assert Worker(store).once()
    completed = store.run(run["id"])
    assert completed["status"] == "completed"
    assert completed["published_attempt_id"] != old["attempt_id"]


@pytest.mark.integration
def test_real_redis_queue_notification(settings):
    import os
    from uuid import uuid4

    url = os.getenv("CANDLELAB_TEST_QUEUE_REDIS_URL")
    if not url:
        pytest.skip("CANDLELAB_TEST_QUEUE_REDIS_URL não configurada.")
    config = settings.model_copy(
        update={"queue_redis_url": url, "mongo_database": "queue_test_" + uuid4().hex}
    )
    queue = JobQueue(config)
    try:
        queue.client.ping()
        queue.notify("run")
        assert queue.client.llen(queue.key) == 1
        queue.wait(threading.Event())
        assert queue.client.llen(queue.key) == 0
    finally:
        queue.client.delete(queue.key)
        queue.close()
