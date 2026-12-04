"""Stop execution: independent report oracle, causal boundaries and exact ledger."""

from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
import json
import math

import pytest

from candlelab.domain.candles import parse_candles
from candlelab.domain.engine import simulate
from candlelab.domain.errors import AppError
from candlelab.domain.orders import OrderIntent
from candlelab.domain.report_stop_strategies import SPECS
from candlelab.domain.series import strategy_series
from candlelab.domain.stop_orders import StopOrderIntent
from candlelab.domain.strategies import resolve, catalog
from test_tutorial import candles


def bar(index, opening, high, low, close):
    c = candles([close])[0]
    return replace(
        c,
        open_time_ms=(index + 1) * 60000,
        close_time_ms=(index + 2) * 60000 - 1,
        open=D(str(opening)),
        high=D(str(high)),
        low=D(str(low)),
        close=D(str(close)),
    )


def run(
    data,
    parameters=None,
    cash=D(1000),
    fee=D(".001"),
    step=D(".000001"),
    strategy="TV_CHANNEL_BREAKOUT@1",
):
    return simulate(
        data,
        strategy,
        {"warmup_bars": 0, "lookback": 1, "tick": "0", **(parameters or {})}
        if strategy == "TV_CHANNEL_BREAKOUT@1"
        else (parameters or {}),
        cash,
        fee,
        step,
    )


def fills(result):
    return [e for e in result["events"] if e["kind"] == "fill"]


@pytest.mark.parametrize(
    "side,opening,high,low,expected",
    [
        ("BUY", 105, 110, 100, 105),
        ("BUY", 95, 101, 91, 100),
        ("BUY", 95, 99, 91, None),
        ("SELL", 85, 90, 80, 85),
        ("SELL", 95, 99, 89, 90),
        ("SELL", 95, 99, 91, None),
    ],
)
def test_stop_reference_price_distinguishes_gap_touch_and_miss(side, opening, high, low, expected):
    intent = StopOrderIntent.parse(
        {"trigger_price": "100" if side == "BUY" else "90", "valid_open_time_ms": 120000}
    )
    actual = intent.reference_price(bar(1, opening, high, low, opening), side)
    assert actual == (D(expected) if expected is not None else None)


def test_gap_fills_and_ledger_reconcile_without_same_bar_reentry():
    data = [bar(0, 95, 100, 90, 95), bar(1, 105, 110, 100, 108), bar(2, 99, 120, 80, 100)]
    result = run(data)
    assert [(e["side"], e["price"], e["time_resolution"]) for e in fills(result)] == [
        ("BUY", "105", "OPEN"),
        ("SELL", "99", "OPEN"),
    ]
    assert len({e["open_time_ms"] for e in fills(result)}) == 2
    assert D(result["summary"]["final_equity"]) - 1000 == D(result["summary"]["realized_pnl"])
    assert sum(D(e["fee"]) for e in fills(result)) == D(result["summary"]["total_fees"])
    cash = D(1000)
    for row in result["ledger"][1:]:
        cash += D(row["cash_delta"])
        assert cash == D(row["cash_after"])
    assert cash == D(result["summary"]["final_cash"])


def test_intrabar_fills_have_only_bar_resolution_and_preserve_trigger():
    data = [bar(0, 95, 100, 90, 95), bar(1, 95, 101, 91, 100), bar(2, 95, 99, 90, 92)]
    result = run(data)
    assert [(e["side"], e["price"]) for e in fills(result)] == [("BUY", "100"), ("SELL", "91")]
    for event, c in zip(fills(result), data[1:]):
        assert event["time_resolution"] == "INTRABAR_UNKNOWN"
        assert event["occurred_at_ms"] == c.close_time_ms
        assert event["price"] == event["trigger_price"]


def test_two_touched_stops_skip_flat_entry_even_with_opening_gap():
    for opening in (95, 105):
        data = [bar(0, 95, 100, 90, 95), bar(1, opening, 110, 85, 100)]
        result = run(data)
        assert not fills(result)
        skipped = next(e for e in result["events"] if e.get("reason") == "AMBIGUOUS_STOP_BAR")
        assert skipped["occurred_at_ms"] == data[1].close_time_ms
        assert skipped["trigger_price"] == "100" and skipped["opposing_trigger_price"] == "90"


def test_untouched_order_expires_and_new_close_replaces_its_level():
    data = [bar(0, 95, 100, 90, 95), bar(1, 95, 99, 91, 95), bar(2, 100, 103, 95, 101)]
    result = run(data)
    miss = next(e for e in result["events"] if e.get("reason") == "STOP_NOT_TOUCHED")
    assert miss["occurred_at_ms"] == data[1].close_time_ms
    buy = fills(result)[0]
    assert buy["trigger_price"] == "99" and buy["price"] == "100"


def test_order_does_not_survive_a_missing_next_calendar_bar():
    result = run([bar(0, 95, 100, 90, 95), bar(2, 105, 110, 95, 108)])
    assert not fills(result)
    assert any(e.get("reason") == "STOP_ORDER_EXPIRED" for e in result["events"])


def test_no_future_bar_and_zero_quantity_never_invent_a_fill():
    result = run([bar(0, 95, 100, 90, 95)])
    assert any(e.get("reason") == "NO_FUTURE_BAR" for e in result["events"])
    result = run([bar(0, 95, 100, 90, 95), bar(1, 105, 110, 95, 108)], cash=D(1), step=D(100))
    assert not fills(result)
    assert result["summary"]["final_cash"] == "1"
    assert any(e.get("reason") == "ZERO_QUANTITY" for e in result["events"])


def test_warmup_allows_first_fill_on_bar_240_not_before_or_one_bar_later():
    data = [bar(i, 95, 100, 90, 95) for i in range(240)] + [bar(240, 105, 110, 95, 108)]
    result = run(data, {"warmup_bars": 240})
    assert fills(result)[0]["open_time_ms"] == data[240].open_time_ms
    assert (
        next(e for e in result["events"] if e["kind"] == "signal")["open_time_ms"]
        == data[239].open_time_ms
    )


def test_pivot_levels_warm_before_trading_and_expiry_does_not_consume_buy():
    spec, p = resolve("TV_PIVOT_REVERSAL@1", {"warmup_bars": 8, "left": 1, "right": 1})
    strategy = spec.factory(p)
    data = [bar(i, 2, h, 1, 2) for i, h in enumerate([10, 12, 10, 9, 8, 7, 6, 5, 4])]
    evaluations = [strategy.on_close(c) for c in data]
    assert all(e.side is None for e in evaluations[:7])
    assert evaluations[7].order["trigger_price"] == "12.01"
    assert evaluations[8].order["trigger_price"] == "12.01"
    strategy.on_fill("BUY", D("12.01"))
    strategy.on_close(bar(9, 2, "3.5", 1, 2))
    strategy.on_fill("SELL", D("0.99"))
    assert strategy.on_close(bar(10, 2, 3, 1, 2)).side is None


@pytest.mark.parametrize(
    "extra",
    [
        {"trigger_price": "0"},
        {"trigger_price": "NaN"},
        {"trigger_price": "Infinity"},
        {"opposing_trigger_price": "-1"},
        {"valid_open_time_ms": True},
        {"valid_open_time_ms": -1},
        {"contract": "STOP_NEXT_BAR@999"},
        {"limit_price": "99"},
        {"maker": True},
    ],
)
def test_stop_contract_rejects_unsupported_or_invalid_values(extra):
    with pytest.raises(AppError):
        StopOrderIntent.parse({"trigger_price": "100", "valid_open_time_ms": 120000, **extra})
    with pytest.raises(AppError):
        OrderIntent.parse({"stop_price": "100"})


@pytest.mark.parametrize("key", list(SPECS))
def test_stop_versions_are_causal_have_metadata_and_cannot_enter_vote_compositions(key):
    data = candles([round(100 + 10 * math.sin(i / 4), 4) for i in range(300)])
    spec, p = resolve(key, {})
    a, b = spec.factory(p), spec.factory(p)
    actual = [a.on_close(c) for c in data]
    assert [b.on_close(c) for c in data[:270]] == actual[:270]
    assert all(e.side is None for e in actual[:239])
    assert all(set(e.values) <= strategy_series(key, p.model_dump()).keys() for e in actual)
    assert not next(i for i in catalog() if i["id"] == key)["combinable"]


REFERENCE = json.loads((Path(__file__).parent / "fixtures/report_stop_reference.json").read_text())


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: c["id"])
def test_stop_fill_decisions_and_base_prices_match_independent_report(case):
    data = parse_candles(REFERENCE["candles"], "1h", 1000)
    result = simulate(data, case["id"], {}, D(1000), D(".001"), D(".000001"))
    indices = {c.open_time_ms: i for i, c in enumerate(data)}
    actual = fills(result)
    assert [(indices[e["open_time_ms"]], e["side"]) for e in actual] == [
        (e["index"], e["side"]) for e in case["fills"]
    ]
    for a, b in zip(actual, case["fills"]):
        assert math.isclose(float(a["price"]), b["base_price"], rel_tol=1e-10, abs_tol=1e-8)


def test_directed_bollinger_rejects_non_spot_direction():
    with pytest.raises(AppError):
        resolve("TV_BOLLINGER_DIRECTED_STOP@1", {"direction": -1})


@pytest.mark.parametrize("key", list(SPECS))
def test_stop_api_worker_persists_contract_metadata_and_event_fields(client, store, key):
    from conftest import upload, session
    from candlelab.worker import Worker

    data = [
        bar(0, 95, 100, 90, 95),
        bar(1, 95, 101, 91, 100),
        bar(2, 95, 99, 90, 92),
        bar(3, 95, 100, 91, 98),
    ]
    rows = [
        [
            c.open_time_ms,
            str(c.open),
            str(c.high),
            str(c.low),
            str(c.close),
            str(c.base_volume),
            c.close_time_ms,
            str(c.quote_volume),
            c.trade_count,
            str(c.taker_base_volume),
            str(c.taker_quote_volume),
            c.reserved,
        ]
        for c in data
    ]
    dataset = upload(client, rows, interval="1m").json()
    sess = session(client, dataset["id"]).json()
    parameters = {"warmup_bars": 0}
    if key == "TV_CHANNEL_BREAKOUT@1":
        parameters.update(lookback=1, tick="0")
    created = client.post(
        f"/api/v1/sessions/{sess['id']}/runs", json={"strategy_id": key, "parameters": parameters}
    )
    assert created.status_code == 202, created.text
    doc = created.json()
    assert doc["policy"]["execution_policy"] == "NEXT_BAR_STOP_ALL_IN_KEEP_OPEN@1"
    assert doc["policy"]["engine_version"] == "CANDLELAB_ENGINE@3"
    assert doc["policy"]["order_contract"] == "STOP_NEXT_BAR@1"
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + doc["id"]).json()
    assert done["status"] == "completed", done
    assert done["series_metadata"] == doc["series_metadata"]
    if key == "TV_CHANNEL_BREAKOUT@1":
        events = client.get(f"/api/v1/runs/{doc['id']}/series?kind=events&limit=1000").json()[
            "items"
        ]
        actual = [e for e in events if e["kind"] == "fill"]
        assert len(actual) == 3
        assert actual[0]["trigger_price"] == "100"
        assert actual[0]["valid_open_time_ms"] == 120000
        assert actual[0]["time_resolution"] == "INTRABAR_UNKNOWN"
        assert actual[0]["occurred_at_ms"] == 179999


def test_stop_can_be_saved_individually_but_not_as_a_vote_member(client):
    created = client.post(
        "/api/v1/strategy-combinations",
        json={
            "name": "Canal stop",
            "kind": "strategy",
            "strategy_id": "TV_CHANNEL_BREAKOUT@1",
            "parameters": {},
        },
    )
    assert created.status_code == 201, created.text
    rejected = client.post(
        "/api/v1/strategy-combinations",
        json={
            "name": "Stops e votos",
            "kind": "custom",
            "members": [{"strategy_id": "TV_CHANNEL_BREAKOUT@1"}, {"strategy_id": "TV_MACD@1"}],
        },
    )
    assert rejected.status_code == 422
