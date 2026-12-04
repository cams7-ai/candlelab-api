from decimal import Decimal as D
from dataclasses import replace
import pytest
from candlelab.domain.execution_profile import simulate_profile, validate_intrabar
from candlelab.domain.errors import AppError
from candlelab.domain.strategy_types import StrategySpec, Parameters, Evaluation
from candlelab.domain.strategies import REGISTRY
from test_tutorial import candles
from conftest import upload, session
from candlelab.worker import Worker


class Signals:
    def __init__(self, p):
        self.count = 0

    def on_close(self, c):
        self.count += 1
        return Evaluation({}, True, "BUY" if self.count == 1 else None, "TEST")

    def on_fill(self, side, price):
        pass


@pytest.fixture
def scripted(monkeypatch):
    monkeypatch.setitem(REGISTRY, "TEST_UNIFORM@1", StrategySpec("Test", Parameters, Signals))
    import candlelab.domain.series

    monkeypatch.setattr(candlelab.domain.series, "strategy_series", lambda *args: {})
    return "TEST_UNIFORM@1"


def run(data, key, **profile):
    return simulate_profile(data, key, {}, D(1000), D(".001"), D(".000001"), profile)


def test_common_costs_and_exact_ledger_with_end_liquidation(scripted):
    result = run(
        candles([100, 101, 105]), scripted, slippage_bps="10", min_notional="5", allocation_pct="95"
    )
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert [e["side"] for e in fills] == ["BUY", "SELL"]
    assert D(fills[0]["price"]) == D("101.101") and D(fills[1]["price"]) == D("104.895")
    assert result["summary"]["final_position_qty"] == "0"
    assert D(result["summary"]["final_equity"]) - 1000 == D(result["summary"]["realized_pnl"])
    assert sum(D(r["cash_delta"]) for r in result["ledger"]) == D(result["summary"]["final_cash"])


def test_same_bar_bracket_is_conservative_and_no_reentry(scripted):
    data = candles([100, 100, 110])
    data[1] = replace(data[1], low=D(90), high=D(120))
    result = run(data, scripted, slippage_bps="0", stop_loss_pct="5", take_profit_pct="10")
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert [e["side"] for e in fills] == ["BUY", "SELL"]
    assert fills[-1]["reason"] == "PROTECTIVE_STOP" and fills[-1]["price"] == "95"


def test_intrabar_ordering_and_primary_ohlc_consistency(scripted):
    minute = candles([100, 100, 100, 100, 100, 100, 112, 112, 112, 112])
    minute = [
        replace(c, high=max(c.high, D(112)) if i == 6 else c.high) for i, c in enumerate(minute)
    ]
    primary = []
    for i in range(0, 10, 5):
        group = minute[i : i + 5]
        primary.append(
            replace(
                group[0],
                open_time_ms=group[0].open_time_ms,
                close_time_ms=group[-1].close_time_ms,
                high=max(c.high for c in group),
                low=min(c.low for c in group),
                close=group[-1].close,
            )
        )
    validate_intrabar(primary, minute)
    result = simulate_profile(
        primary,
        scripted,
        {},
        D(1000),
        D(0),
        D(".001"),
        dict(slippage_bps="0", take_profit_pct="10"),
        intrabars=minute,
    )
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert fills[-1]["reason"] == "TAKE_PROFIT"
    assert fills[-1]["execution_bar_open_time_ms"] == minute[6].open_time_ms
    assert len(result["indicators"]) == 2 and all(
        e["open_time_ms"] in [c.open_time_ms for c in primary] for e in fills
    )
    with pytest.raises(AppError):
        validate_intrabar(primary, minute[:-1])
    with pytest.raises(AppError):
        validate_intrabar([replace(primary[0], high=D(999)), primary[1]], minute)


def test_profile_http_worker_and_explicit_policy(client, store, rows):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/runs",
        headers={"Idempotency-Key": "uniform-test"},
        json=dict(
            strategy_id="SMA_CROSS@1",
            parameters=dict(short_window=2, long_window=3),
            execution=dict(slippage_bps="2", end_policy="liquidate"),
        ),
    )
    assert response.status_code == 202, response.text
    run = response.json()
    conflict = client.post(
        f"/api/v1/sessions/{sess['id']}/runs",
        headers={"Idempotency-Key": "uniform-test"},
        json=dict(
            strategy_id="SMA_CROSS@1",
            parameters=dict(short_window=2, long_window=3),
            execution=dict(slippage_bps="3", end_policy="liquidate"),
        ),
    )
    assert conflict.status_code == 409
    assert run["policy"]["execution_policy"] == "UNIFORM_SPOT@1"
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed", final["error"]
    assert final["summary"]["final_position_qty"] == "0"

    # Existing published results must remain readable, including uniform-engine tags.
    saved = store.db.runs.find_one({"id": run["id"]})
    expected = [
        doc["point"]
        for doc in store.db.series.find(
            {
                "run_id": run["id"],
                "attempt_id": saved["published_attempt_id"],
                "kind": "events",
            }
        ).sort([("open_time_ms", 1), ("seq", 1)])
    ]
    actual = []
    cursor = None
    while True:
        params = {"kind": "events", "limit": 2}
        if cursor:
            params["cursor"] = cursor
        response = client.get(f"/api/v1/runs/{run['id']}/series", params=params)
        assert response.status_code == 200, response.text
        page = response.json()
        actual.extend(page["items"])
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(actual) == len(expected) > 0
    for original, serialized in zip(expected, actual, strict=True):
        for key in ("id", "order_type", "time_resolution", "execution_bar_open_time_ms"):
            assert serialized.get(key) == original.get(key)


def test_order_composition_rejects_conflicting_order_intents():
    from types import SimpleNamespace
    from candlelab.domain.order_composition import OrderComposition, OrderCompositionParameters

    combined = OrderComposition(OrderCompositionParameters(buy_rule="any"))
    combined.strategies = [
        SimpleNamespace(
            on_close=lambda c: Evaluation({}, True, "BUY", "TEST", order={"limit_price": "100"})
        ),
        SimpleNamespace(
            on_close=lambda c: Evaluation({}, True, "BUY", "TEST", order={"limit_price": "101"})
        ),
    ]
    result = combined.on_close(candles([100])[0])
    assert result.side is None and result.reason == "ORDER_CONFLICT"


def test_real_minute_link_is_snapshotted_and_protected_from_deletion(client, store):
    import json
    import gzip
    from pathlib import Path

    ref = json.loads(
        gzip.decompress(
            (
                Path(__file__).parent / "fixtures/report_intrabar_profile_reference.json.gz"
            ).read_bytes()
        )
    )
    minutes = upload(client, ref["candles"], interval="1m").json()
    primary = upload(client, ref["primary"], interval="1h").json()
    sess = session(client, primary["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/runs",
        json=dict(
            strategy_id="SMA_CROSS@1",
            parameters=dict(short_window=2, long_window=3),
            execution=dict(
                intrabar_dataset_id=minutes["id"], stop_loss_pct="1", take_profit_pct="2"
            ),
        ),
    )
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["policy"]["intrabar_content_hash"] == minutes["content_hash"]
    assert client.delete("/api/v1/datasets/" + minutes["id"]).status_code == 409
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed", final["error"]
    assert final["summary"]["final_position_qty"] == "0"


@pytest.mark.parametrize(
    "order_type",
    [
        "MARKET",
        "MARKET_CLOSE",
        "STOP",
        "LIMIT",
        "PROTECTIVE_STOP",
        "TAKE_PROFIT",
        "STOP_NEXT_BAR@1",
        "REPORT_MARKET_RISK@1",
        "PROTECTIVE_STOP@1",
        "TAKE_PROFIT@1",
    ],
)
@pytest.mark.parametrize("resolution", ["BAR", "1m", "OPEN", "CLOSE", "INTRABAR_UNKNOWN"])
def test_event_contract_preserves_supported_engine_tags(order_type, resolution):
    from candlelab.schemas import EventPoint

    event = dict(
        id="saved-fill",
        seq=1,
        kind="fill",
        side="BUY",
        open_time_ms=0,
        occurred_at_ms=59999,
        order_type=order_type,
        time_resolution=resolution,
        execution_bar_open_time_ms=0,
    )
    result = EventPoint.model_validate(event).model_dump()
    assert result["order_type"] == order_type
    assert result["time_resolution"] == resolution
    assert result["execution_bar_open_time_ms"] == 0


def test_uniform_liquidation_events_are_readable_through_http(
    client, store, rows, scripted, monkeypatch
):
    monkeypatch.setattr("candlelab.application.service.strategy_series", lambda *args: {})
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    created = client.post(
        f"/api/v1/sessions/{sess['id']}/runs",
        json={
            "strategy_id": scripted,
            "parameters": {},
            "execution": {"end_policy": "liquidate"},
        },
    )
    assert created.status_code == 202, created.text
    assert Worker(store).once()
    response = client.get(f"/api/v1/runs/{created.json()['id']}/series", params={"kind": "events"})
    assert response.status_code == 200, response.text
    closing = [
        event for event in response.json()["items"] if event.get("order_type") == "MARKET_CLOSE"
    ]
    assert [event["kind"] for event in closing] == ["signal", "fill"]
    assert closing[-1]["time_resolution"] == "CLOSE"


def daily_uniform(data, **kwargs):
    return simulate_profile(
        data,
        "TV_BAR_UP_DOWN@1",
        {"warmup_bars": 0, "daily_loss_pct": "1"},
        D(10000),
        D(0),
        D(1),
        {
            "allocation_pct": "100",
            "min_notional": "0",
            "slippage_bps": "0",
            "end_policy": "keep_open",
        },
        **kwargs,
    )


def test_uniform_daily_loss_blocks_buys_and_exits_on_next_open():
    from test_report_final import daily_data

    data = daily_data()
    result = daily_uniform(data)
    fills = [event for event in result["events"] if event["kind"] == "fill"]
    assert [(event["side"], event["open_time_ms"]) for event in fills] == [
        ("BUY", data[2].open_time_ms),
        ("SELL", data[4].open_time_ms),
    ]
    assert fills[-1]["price"] == str(data[4].open)
    assert fills[-1]["reason"] == "DAILY_LOSS_EXIT"
    signal = next(
        event
        for event in result["events"]
        if event.get("reason") == "DAILY_LOSS_EXIT" and event["kind"] == "signal"
    )
    assert signal["occurred_at_ms"] == data[3].close_time_ms
    assert any(event.get("reason") == "DAILY_LOSS_BLOCK" for event in result["events"])
    assert all(point["values"]["daily_peak"] is not None for point in result["indicators"])
    assert result["indicators"][-1]["values"]["daily_blocked"] == "1"
    assert D(result["summary"]["final_equity"]) - 10000 == D(result["summary"]["realized_pnl"])


def test_uniform_daily_exit_survives_utc_midnight_and_resets_gate():
    from test_report_final import daily_data

    data = [
        replace(c, open_time_ms=c.open_time_ms + 86100000, close_time_ms=c.close_time_ms + 86100000)
        for c in daily_data()[:5]
    ]
    result = daily_uniform(data)
    fills = [event for event in result["events"] if event["kind"] == "fill"]
    assert fills[-1]["reason"] == "DAILY_LOSS_EXIT"
    assert fills[-1]["open_time_ms"] == data[4].open_time_ms
    assert result["indicators"][-1]["values"]["daily_blocked"] == "0"


def test_original_uniform_daily_engine_remains_replayable():
    from test_report_final import daily_data

    result = daily_uniform(daily_data(), apply_daily_risk=False)
    assert all(point["values"]["daily_peak"] is None for point in result["indicators"])
    assert not any(event.get("reason") == "DAILY_LOSS_EXIT" for event in result["events"])


def test_new_daily_runs_publish_corrected_risk_policy(client, store, rows):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/runs",
        json={
            "strategy_id": "TV_BAR_UP_DOWN@1",
            "parameters": {"warmup_bars": 0},
            "execution": {"end_policy": "keep_open"},
        },
    )
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["policy"]["engine_version"] == "CANDLELAB_UNIFORM_SPOT@2"
    assert run["policy"]["strategy_risk_policy"] == "DAILY_UTC_LOSS@1"
    assert Worker(store).once()
    response = client.get(f"/api/v1/runs/{run['id']}/series", params={"kind": "indicators"})
    assert response.status_code == 200, response.text
    assert response.json()["items"]
    assert all(point["values"]["daily_peak"] is not None for point in response.json()["items"])
