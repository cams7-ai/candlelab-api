import json
import logging
from unittest.mock import Mock

import pytest

from candlelab.application.service import Service
from candlelab.domain.errors import AppError
from candlelab.domain.observation import execution_observer
from candlelab.infrastructure.execution_logging import ExecutionLogs
from candlelab.schemas import RunRequest
from candlelab.worker import Worker


@pytest.fixture
def queued_run(settings, store, rows):
    service = Service(settings, store, None)
    dataset = service.upload(json.dumps(rows).encode(), "test.json", "BTCUSDT", "5m")
    session = store.create_session(
        {"dataset_id": dataset["id"], "name": "test", "initial_cash": "1000", "fee_rate": "0.001"}
    )
    return service.run(
        session["id"],
        RunRequest(strategy_id="SMA_CROSS@1", parameters={"short_window": 2, "long_window": 3}),
        None,
    )


def test_worker_logs_stages_and_real_indicators_with_context(store, queued_run, caplog):
    with caplog.at_level(logging.INFO, logger="candlelab.worker"):
        assert Worker(store).once()
    completed = store.run(queued_run["id"])
    messages = [record.getMessage() for record in caplog.records]
    stages = [
        "Iniciando tarefa",
        "Preparando leitura",
        "Dataset disponível",
        "Lendo candles",
        "Iniciando cálculo do indicador SMA@1",
        "Cálculo concluído",
        "Gravando séries",
        "concluída em",
    ]
    positions = [
        next(i for i, message in enumerate(messages) if stage in message) for stage in stages
    ]
    assert positions == sorted(positions)
    assert completed["status"] == "completed"
    for record in caplog.records:
        assert record.run_id == queued_run["id"]
        assert record.attempt_id == completed["published_attempt_id"]
        assert record.strategy_id == "SMA_CROSS@1"
        assert f"execucao={queued_run['id']}" in record.getMessage()
    assert "Sinal da estratégia" not in caplog.text
    assert execution_observer.get() is None


def test_debug_reports_strategy_parameters_and_signals(store, queued_run, caplog):
    with caplog.at_level(logging.DEBUG, logger="candlelab.worker"):
        Worker(store).once()
    assert "short_window" in caplog.text
    assert "Indicador SMA@1; parâmetros=" in caplog.text
    assert "Sinal da estratégia: lado=" in caplog.text


def test_progress_is_throttled_by_time(settings, caplog, monkeypatch):
    clock = Mock(return_value=0)
    monkeypatch.setattr("candlelab.infrastructure.execution_logging.time.monotonic", clock)
    reports = ExecutionLogs(
        {"id": "run", "attempt_id": "attempt", "strategy_id": "SMA_CROSS@1"}, settings
    )
    reports.total = 1000
    with caplog.at_level(logging.INFO, logger="candlelab.worker"):
        clock.return_value = 1
        reports.observe("progress", count=100, open_time_ms=10)
        assert not caplog.records
        clock.return_value = 5
        reports.observe("progress", count=200, open_time_ms=20)
        clock.return_value = 6
        reports.observe("progress", count=300, open_time_ms=30)
        assert len(caplog.records) == 1
        assert "200/1000 candles (20.0%)" in caplog.text
        clock.return_value = 10
        reports.observe("progress", count=400, open_time_ms=40)
        assert len(caplog.records) == 2


def test_large_snapshot_is_summarized_in_debug(settings, caplog):
    reports = ExecutionLogs({"id": "run", "attempt_id": "attempt", "strategy_id": "test"}, settings)
    snapshot = "sensitive-large-snapshot" * 100
    with caplog.at_level(logging.DEBUG, logger="candlelab.worker"):
        reports.parameters("Estratégia", {"snapshot_json": snapshot, "period": 20})
    assert snapshot not in caplog.text
    assert f"<{len(snapshot)} caracteres>" in caplog.text
    assert "'period': 20" in caplog.text


def test_failure_restores_observer_and_logs_context(store, queued_run, monkeypatch, caplog):
    previous = Mock()
    token = execution_observer.set(previous)
    monkeypatch.setattr(
        "candlelab.worker.simulate",
        Mock(side_effect=AppError("TEST_FAILURE", "Falha controlada.", status=422)),
    )
    try:
        Worker(store).once()
        assert execution_observer.get() is previous
        assert store.run(queued_run["id"])["status"] == "failed"
        assert "código=TEST_FAILURE" in caplog.text
        assert f"execucao={queued_run['id']}" in caplog.text
    finally:
        execution_observer.reset(token)


def test_unpublished_results_are_not_logged_as_completed(store, queued_run, monkeypatch, caplog):
    monkeypatch.setattr(store, "save_results", lambda *args: False)
    with caplog.at_level(logging.INFO, logger="candlelab.worker"):
        Worker(store).once()
    assert "LEASE_LOST" in caplog.text
    assert "concluída em" not in caplog.text


@pytest.mark.parametrize("engine", ["standard", "profile", "analysis", "protected", "external"])
def test_all_engines_report_processed_candles(engine):
    from decimal import Decimal

    from candlelab.domain.analysis import simulate_analysis
    from candlelab.domain.execution_profile import simulate_profile
    from test_tutorial import candles, run

    data = candles([100 + i % 10 for i in range(200)])
    events = []
    token = execution_observer.set(lambda event, **details: events.append((event, details)))
    try:
        if engine == "analysis":
            result = simulate_analysis(
                data,
                {
                    "indicators": [
                        {"key": "average", "indicator_id": "SMA@1", "parameters": {"period": 2}}
                    ]
                },
            )
        elif engine == "profile":
            result = simulate_profile(
                data,
                "SMA_CROSS@1",
                {"short_window": 2, "long_window": 3},
                Decimal(1000),
                Decimal(".001"),
                Decimal(".000001"),
                {},
            )
        else:
            strategy = {
                "standard": "SMA_CROSS@1",
                "protected": "TV_BAR_UP_DOWN@1",
                "external": "ARBITRAGE@1",
            }[engine]
            result = run(strategy, data)
    finally:
        execution_observer.reset(token)
    progress = [details for event, details in events if event == "progress"]
    assert [entry["count"] for entry in progress] == [100, 200]
    assert progress[-1]["open_time_ms"] == data[-1].open_time_ms
    assert len(result["indicators"]) == 200
