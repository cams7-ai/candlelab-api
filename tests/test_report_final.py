"""Independent report oracles plus adversarial risk ordering and conservation."""

import json
import math
from pathlib import Path
from dataclasses import replace
from decimal import Decimal as D
from fractions import Fraction as F

import pytest

from candlelab.domain.candles import parse_candles
from candlelab.domain.engine import simulate
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.report_final_strategies import SPECS
from candlelab.domain.strategies import resolve
from candlelab.domain.series import strategy_series
from test_stop_orders import bar

REFERENCE = json.loads((Path(__file__).parent / "fixtures/report_final_reference.json").read_text())


def close(actual, expected):
    if expected is None:
        assert actual is None
    else:
        assert actual is not None
        assert math.isclose(float(actual), expected, rel_tol=1e-9, abs_tol=1e-8), (actual, expected)


@pytest.mark.parametrize("case", REFERENCE["indicators"], ids=lambda c: c["id"])
def test_components_match_independent_report(case):
    data = parse_candles(REFERENCE["candles"], "1h", 1000)
    graph = IndicatorGraph()
    for i, c in enumerate(data):
        values = graph.read(case["id"], {}, c)
        for key, expected in case["series"].items():
            close(values[key], expected[i])


def test_adx_box_uses_only_the_previously_known_box():
    data = parse_candles(REFERENCE["candles"], "1h", 1000)
    spec, p = resolve("TV_ADX_BREAKOUT@1", {})
    s = spec.factory(p)
    for i, c in enumerate(data):
        values = s.on_close(c).values
        for name, expected in REFERENCE["adx_box"].items():
            close(values[name], expected[i])


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: c["id"])
def test_fill_decisions_match_report_with_explicit_risk_profile(case):
    data = parse_candles(REFERENCE["candles"], "1h", 1000)
    result = simulate(data, case["id"], {}, D(10000), D(".001"), D(".00001"))
    indices = {c.open_time_ms: i for i, c in enumerate(data)}
    actual = [e for e in result["events"] if e["kind"] == "fill"]
    assert [(indices[e["open_time_ms"]], e["side"]) for e in actual] == [
        (e["index"], e["side"]) for e in case["fills"]
    ]
    if case["id"] != "TV_ADX_BREAKOUT@1":
        for a, b in zip(actual, case["fills"]):
            close(D(a["price"]), b["price"])
            assert abs(D(a["quantity"]) - D(str(b["quantity"]))) <= D(".000010000001")
    summary = result["summary"]
    assert F(summary["final_equity"]) - 10000 == F(summary["realized_pnl"]) + F(
        summary["unrealized_pnl"]
    )


def execute(key, data, parameters=None, step=D(1)):
    return simulate(
        data,
        key,
        {"warmup_bars": 0, "slippage_bps": "0", "min_notional": "0", **(parameters or {})},
        D(10000),
        D(0),
        step,
    )


def greedy(data, **parameters):
    return execute(
        "TV_GREEDY@1",
        data,
        {"tick": "1", "stop_ticks": 10, "target_ticks": 10, "max_daily_fills": 100, **parameters},
    )


def fills(result):
    return [e for e in result["events"] if e["kind"] == "fill"]


def setup():
    return [bar(0, 100, 101, 99, 100), bar(1, 103, 105, 102, 104), bar(2, 104, 108, 103, 107)]


def test_greedy_additions_use_initial_budget_and_stop_at_entry_cap():
    data = setup() + [bar(3, 108, 111, 106, 110), bar(4, 110, 111, 109, 110)]
    r = greedy(data, max_entries=2)
    assert [e["price"] for e in fills(r)] == ["104", "108"]
    assert r["summary"]["final_position_qty"] == "18"
    assert r["summary"]["final_cash"] == "8092"
    assert r["indicators"][-1]["values"]["average_entry"] == "106"
    assert any(e.get("reason") == "MAX_POSITION_ENTRIES" for e in r["events"])


def test_daily_fill_limit_blocks_additions_but_never_protective_sales():
    data = setup() + [bar(3, 108, 111, 103, 110), bar(4, 108, 109, 90, 100)]
    r = greedy(data, max_daily_fills=1)
    assert [e["side"] for e in fills(r)] == ["BUY", "SELL"]
    assert any(e.get("reason") == "DAILY_FILL_LIMIT" for e in r["events"])
    assert r["indicators"][-1]["values"]["daily_fills"] == "2"


def test_daily_fill_counter_resets_at_utc_midnight():
    data = setup() + [bar(3, 108, 111, 106, 110)]
    data = [
        replace(c, open_time_ms=c.open_time_ms + 86160000, close_time_ms=c.close_time_ms + 86160000)
        for c in data
    ]
    r = greedy(data, max_daily_fills=1)
    assert len(fills(r)) == 2
    assert r["indicators"][-1]["values"]["daily_fills"] == "1"


def test_new_profit_target_cannot_fill_on_entry_bar():
    data = setup()
    data[2] = bar(2, 104, 120, 103, 107)
    data.append(bar(3, 108, 115, 105, 109))
    r = greedy(data)
    assert [e["side"] for e in fills(r)] == ["BUY", "SELL"]
    assert fills(r)[1]["open_time_ms"] == data[3].open_time_ms
    assert fills(r)[1]["price"] == "114"
    assert fills(r)[1]["order_type"] == "TAKE_PROFIT@1"


def test_adverse_stop_can_fill_after_entry_without_assuming_a_favorable_target():
    data = setup()
    data[2] = bar(2, 104, 120, 90, 100)
    r = greedy(data)
    assert [(e["side"], e["price"]) for e in fills(r)] == [("BUY", "104"), ("SELL", "94")]
    assert fills(r)[1]["reason"] == "ADVERSE_STOP_ON_ENTRY_BAR"
    assert fills(r)[1]["time_resolution"] == "INTRABAR_UNKNOWN"
    assert fills(r)[0]["seq"] < fills(r)[1]["seq"]


def test_existing_stop_wins_over_target_and_prevents_reentry():
    r = greedy(setup() + [bar(3, 104, 120, 90, 100)])
    assert len(fills(r)) == 2
    assert fills(r)[1]["price"] == "94"
    assert fills(r)[1]["reason"] == "STOP_AND_TARGET_STOP_FIRST"


@pytest.mark.parametrize(
    "opening,price,reason", [(100, "100", "SIGNAL_EXIT"), (85, "85", "PROTECTIVE_STOP_GAP")]
)
def test_scheduled_exit_beats_intrabar_stop_except_for_opening_stop_gap(opening, price, reason):
    data = setup()
    data[2] = bar(2, 100, 105, 99, 101)
    data.append(bar(3, opening, 120, 80, 100))
    r = greedy(data)
    assert fills(r)[1]["price"] == price and fills(r)[1]["reason"] == reason
    assert fills(r)[1]["time_resolution"] == "OPEN"


def daily_data():
    return [
        bar(0, 100, 101, 99, 100),
        bar(1, 101, 103, 100, 102),
        bar(2, 102, 105, 100, 104),
        bar(3, 104, 105, 100, 101),
        bar(4, 100, 101, 99, 100),
        bar(5, 102, 104, 101, 103),
        bar(6, 103, 104, 102, 103),
    ]


def test_daily_loss_is_marked_at_close_and_exits_only_at_next_open():
    data = daily_data()
    r = execute("TV_BAR_UP_DOWN@1", data, {"allocation_pct": "100"})
    assert [(e["side"], e["open_time_ms"]) for e in fills(r)] == [
        ("BUY", data[2].open_time_ms),
        ("SELL", data[4].open_time_ms),
    ]
    signal = next(
        e for e in r["events"] if e.get("reason") == "DAILY_LOSS_EXIT" and e["kind"] == "signal"
    )
    assert signal["occurred_at_ms"] == data[3].close_time_ms
    assert any(e.get("reason") == "DAILY_LOSS_BLOCK" for e in r["events"])
    assert r["indicators"][-1]["values"]["daily_blocked"] == "1"


def test_pending_daily_exit_survives_midnight_while_buy_block_resets():
    data = [
        replace(c, open_time_ms=c.open_time_ms + 86100000, close_time_ms=c.close_time_ms + 86100000)
        for c in daily_data()[:5]
    ]
    r = execute("TV_BAR_UP_DOWN@1", data, {"allocation_pct": "100"})
    assert fills(r)[1]["reason"] == "DAILY_LOSS_EXIT"
    assert r["indicators"][-1]["values"]["daily_blocked"] == "0"


def test_frozen_entry_atr_and_trailing_are_used_only_on_the_following_bar():
    data = [bar(i, 100 + i, 101 + i, 99 + i, 100 + i) for i in range(201)]
    data.extend([bar(201, 310, 320, 305, 315), bar(202, 315, 317, 313, 314)])
    r = execute("TV_TECHNICAL_RATINGS@1", data, {"atr_period": 2})
    assert [(e["side"], e["open_time_ms"]) for e in fills(r)] == [
        ("BUY", data[200].open_time_ms),
        ("SELL", data[202].open_time_ms),
    ]
    assert r["indicators"][201]["values"]["entry_atr"] == "2"
    assert r["indicators"][201]["values"]["trailing_stop"] == "316"
    assert D(r["indicators"][201]["values"]["atr"]) > 2
    assert fills(r)[1]["price"] == "315"


def test_optional_final_liquidation_has_known_close_time():
    r = greedy(setup(), end_policy="liquidate")
    assert r["summary"]["final_position_qty"] == "0"
    assert fills(r)[1]["reason"] == "END_OF_DATASET"
    assert fills(r)[1]["time_resolution"] == "CLOSE"
    assert fills(r)[1]["occurred_at_ms"] == setup()[-1].close_time_ms
    assert r["indicators"][-1]["values"]["entry_count"] == "0"


def test_protection_tickets_are_not_retroactively_changed_or_given_two_outcomes():
    r = greedy(setup() + [bar(3, 108, 111, 106, 110), bar(4, 110, 111, 109, 110)])
    signals = {e["id"]: e for e in r["events"] if e["kind"] == "signal"}
    outcomes = {}
    for e in r["events"]:
        if e["kind"] != "signal":
            outcomes.setdefault(e["signal_id"], []).append(e)
    assert all(len(v) == 1 for v in outcomes.values())
    assert set(signals) == set(outcomes)
    for ticket in signals.values():
        if ticket.get("order_type") == "TAKE_PROFIT@1":
            assert ticket["valid_open_time_ms"] > ticket["occurred_at_ms"]


@pytest.mark.parametrize("key", list(SPECS))
def test_new_ids_have_complete_metadata_and_preserve_causal_prefixes(key):
    data = [bar(i, 100 + i % 7, 102 + i % 7, 98 + i % 7, 101 + i % 7) for i in range(300)]
    spec, p = resolve(key, {})
    a, b = spec.factory(p), spec.factory(p)
    all_evaluations = [a.on_close(c) for c in data]
    assert [b.on_close(c) for c in data[:270]] == all_evaluations[:270]
    assert all(
        set(e.values) <= strategy_series(key, p.model_dump()).keys() for e in all_evaluations
    )


@pytest.mark.parametrize("key", list(SPECS))
def test_final_api_worker_contract(client, store, key):
    from conftest import upload, session
    from candlelab.worker import Worker

    rows = json.loads((Path(__file__).parent / "fixtures/report_stop_reference.json").read_text())[
        "candles"
    ]
    dataset = upload(client, rows, interval="1h")
    assert dataset.status_code == 200, dataset.text
    sess = session(client, dataset.json()["id"]).json()
    created = client.post(f"/api/v1/sessions/{sess['id']}/runs", json={"strategy_id": key})
    assert created.status_code == 202, created.text
    run = created.json()
    risk = key != "TV_ADX_BREAKOUT@1"
    assert run["policy"]["engine_version"] == (
        "CANDLELAB_ENGINE@4" if risk else "CANDLELAB_ENGINE@1"
    )
    if risk:
        assert run["policy"]["execution_policy"] == "REPORT_MARKET_RISK@1"
        assert run["policy"]["slippage"] == "0.0005"
        assert run["policy"]["end_policy"] == "keep_open"
        assert run["policy"]["min_notional"] == "5"
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed", done
    assert done["series_metadata"] == run["series_metadata"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators&limit=1000").json()[
        "items"
    ]
    assert len(points) == len(rows)
    assert all(set(p["values"]) <= set(run["series_metadata"]) for p in points)


@pytest.mark.parametrize(
    "key,parameters",
    [
        ("TV_GREEDY@1", {"max_entries": True}),
        ("TV_GREEDY@1", {"max_daily_fills": 0}),
        ("TV_GREEDY@1", {"entry_budget_pct": "101"}),
        ("TV_GREEDY@1", {"tick": "0"}),
        ("TV_GREEDY@1", {"allocation_pct": "50"}),
        ("TV_BAR_UP_DOWN@1", {"daily_loss_pct": "0"}),
        ("TV_BAR_UP_DOWN@1", {"daily_loss_pct": "0.0000000000001"}),
        ("TV_TECHNICAL_RATINGS@1", {"buy_threshold": "-0.5", "sell_threshold": "0.5"}),
        ("TV_TECHNICAL_RATINGS@1", {"stop_atr": "0"}),
        ("TV_TECHNICAL_RATINGS@1", {"slippage_bps": "1001"}),
        ("TV_TECHNICAL_RATINGS@1", {"min_notional": "-1"}),
        ("TV_TECHNICAL_RATINGS@1", {"end_policy": "unknown"}),
        ("TV_ADX_BREAKOUT@1", {"adx_limit": "101"}),
    ],
)
def test_final_parameters_reject_invalid_risk_configuration(key, parameters):
    with pytest.raises(AppError):
        resolve(key, parameters)


def test_minimum_notional_rejects_before_changing_cash_or_position():
    r = greedy(setup(), min_notional="1001")
    assert not fills(r)
    assert r["summary"]["final_cash"] == "10000"
    assert r["summary"]["final_position_qty"] == "0"
    assert any(e.get("reason") == "MIN_NOTIONAL" for e in r["events"])


def test_zero_range_dmi_is_null_and_recovers_after_valid_observations():
    graph = IndicatorGraph()
    data = [bar(i, 100, 100, 100, 100) for i in range(30)] + [
        bar(i, 100, 101, 99, 100) for i in range(30, 50)
    ]
    observed = [graph.read("DMI@1", {"period": 2}, c) for c in data]
    assert all(v["adx"] is None for v in observed)
    assert observed[-1]["atr"] > 0
    assert observed[-1]["plus_di"] == observed[-1]["minus_di"] == 0
