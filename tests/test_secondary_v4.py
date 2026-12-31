import hashlib
import json
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest

from candlelab.domain.engine import simulate
from candlelab.domain.errors import AppError
from candlelab.domain.report_stop_strategies import (
    ReportStopStrategy,
    StopSpec,
    StopPlan,
)
from candlelab.domain.report_strategies import TradingParameters
from candlelab.domain.secondary_signals import (
    CONTRACT,
    SecondarySignals,
    simulate_secondary,
)
from candlelab.domain.strategy_types import Evaluation, Parameters
from candlelab.worker import Worker
from test_secondary_signals import series, setup_run


def config(**values):
    return SecondarySignals(
        dataset_id="source",
        interval="5m",
        context_period=2,
        trend_filter=False,
        confirmation_filter=False,
        body_filter=False,
        **values,
    ).model_dump()


def run_script(
    monkeypatch,
    script,
    *,
    cooldown=0,
    additions=False,
    contract=CONTRACT,
    source=None,
    strategy_id="TEST",
    parameters=None,
):
    main, lower = source or series()

    class Script:
        def __init__(self):
            self.index = -1

        def on_close(self, candle):
            self.index += 1
            item = script.get(self.index)
            side, order = item if isinstance(item, tuple) else (item, None)
            return Evaluation({}, True, side, "TEST", order)

    monkeypatch.setattr(
        "candlelab.domain.primary_execution.resolve",
        lambda *a: (
            SimpleNamespace(factory=lambda p: Script(), allows_position_additions=additions),
            parameters or Parameters(),
        ),
    )
    return simulate_secondary(
        main,
        strategy_id,
        {},
        D(1000),
        D(".001"),
        D(".000001"),
        secondary_candles=lower,
        secondary_config=config(cooldown_bars=cooldown),
        secondary_contract=contract,
        base_runner=simulate,
    )


@pytest.mark.parametrize("version", ["1", "2", "3"])
def test_old_contracts_preserve_complete_results(version):
    main, lower = series()
    cfg = SecondarySignals(
        dataset_id="source",
        interval="5m",
        context_period=2,
        confirmations=1,
        cooldown_bars=0,
        min_body_ratio="0",
        warmup_basis="secondary",
    )
    result = simulate_secondary(
        main,
        "TV_BAR_UP_DOWN@1",
        {"warmup_bars": 2},
        D(1000),
        D(".001"),
        D(".000001"),
        secondary_candles=lower,
        secondary_config=cfg.model_dump(),
        secondary_contract="SECONDARY_SIGNALS@" + version,
        base_runner=simulate,
    )
    from candlelab.schemas import Summary

    assert "max_drawdown_primary_pct" not in Summary(**result["summary"]).model_dump(mode="json")
    expected = json.loads(
        (Path(__file__).parent / "fixtures/secondary_legacy_contracts.json").read_text()
    )
    assert (
        hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest() == expected[version]
    )


def test_cancelled_unfilled_buy_does_not_start_cooldown(monkeypatch):
    script = {0: "BUY", 1: "SELL", 2: "BUY"}
    new = run_script(monkeypatch, script, cooldown=1000)
    old = run_script(monkeypatch, script, cooldown=1000, contract="SECONDARY_SIGNALS@3")
    assert new["summary"]["buy_fills"] == 1
    assert old["summary"]["buy_fills"] == 0


def test_failed_trigger_does_not_start_cooldown(monkeypatch):
    result = run_script(
        monkeypatch, {0: ("BUY", {"trigger_price": "1000"}), 12: "BUY"}, cooldown=1000
    )
    assert result["summary"]["buy_fills"] == 1
    assert any(e.get("reason") == "PRIMARY_OPEN_TRIGGER_NOT_MET" for e in result["events"])


def test_cooldown_uses_executed_time_and_allows_exact_boundary(monkeypatch):
    orders = {i: ("BUY", {"installments": 10}) for i in (0, 12, 24)}
    hourly = run_script(monkeypatch, orders, cooldown=12, additions=True)
    two_hours = run_script(monkeypatch, orders, cooldown=24, additions=True)
    main, _ = series()
    assert [e["occurred_at_ms"] for e in hourly["events"] if e["kind"] == "fill"] == [
        c.open_time_ms for c in main[1:4]
    ]
    assert [e["occurred_at_ms"] for e in two_hours["events"] if e["kind"] == "fill"] == [
        main[1].open_time_ms,
        main[3].open_time_ms,
    ]
    assert any(e.get("reason") == "SECONDARY_COOLDOWN" for e in two_hours["events"])


def test_greedy_additions_respect_native_entry_cap(monkeypatch):
    parameters = SimpleNamespace(
        slippage_bps="5",
        min_notional="5",
        end_policy="keep_open",
        tick="1",
        stop_ticks=1000000,
        target_ticks=1000000,
        entry_budget_pct="10",
        max_entries=2,
        max_daily_fills=100,
    )
    result = run_script(
        monkeypatch,
        {0: "BUY", 12: "BUY", 24: "BUY"},
        additions=True,
        strategy_id="TV_GREEDY@1",
        parameters=parameters,
    )
    assert result["summary"]["buy_fills"] == 2
    assert any(e.get("reason") == "MAX_POSITION_ENTRIES" for e in result["events"])
    old = run_script(
        monkeypatch,
        {0: "BUY", 12: "BUY", 24: "BUY"},
        additions=True,
        strategy_id="TV_GREEDY@1",
        parameters=parameters,
        contract="SECONDARY_SIGNALS@3",
    )
    assert old["summary"]["buy_fills"] == 1


def stop_run(monkeypatch, plan, *, source=None, contract=CONTRACT):
    main, lower = source or series()
    instances = []
    spec = StopSpec(15, "probe", TradingParameters, lambda p: (), plan, (), (), "probe")

    def factory(p):
        value = ReportStopStrategy(p, spec)
        instances.append(value)
        return value

    monkeypatch.setattr(
        "candlelab.domain.primary_execution.resolve",
        lambda *a: (SimpleNamespace(factory=factory), TradingParameters(warmup_bars=1)),
    )
    result = simulate_secondary(
        main,
        "TEST",
        {},
        D(1000),
        D(".001"),
        D(".000001"),
        secondary_candles=lower,
        secondary_config=config(cooldown_bars=0, warmup_basis="secondary"),
        secondary_contract=contract,
        base_runner=simulate,
    )
    return result, instances[0]


def test_fill_consumes_retained_pivot_not_later_discarded_order(monkeypatch):
    def plan(s, c, v, old):
        return StopPlan(D(1), None, 1 if s.count < 6 else 2, None)

    result, strategy = stop_run(monkeypatch, plan)
    assert result["summary"]["buy_fills"] == 1
    assert strategy.used_buy_token == 1
    _, old = stop_run(monkeypatch, plan, contract="SECONDARY_SIGNALS@3")
    assert old.used_buy_token == 2


def test_touch_while_holding_does_not_consume_unfilled_sell_pivot(monkeypatch):
    _, lower = series()
    lower = lower[:48]
    lower[14] = replace(lower[14], low=D(109))
    for i in range(36, 48):
        price = D(100 + i - 36)
        lower[i] = replace(
            lower[i], open=price, high=price + 2, low=price - 1, close=price + D(".9")
        )
    main = [
        replace(
            lower[i],
            high=max(c.high for c in lower[i : i + 12]),
            low=min(c.low for c in lower[i : i + 12]),
            close=lower[i + 11].close,
            close_time_ms=lower[i + 11].close_time_ms,
            base_volume=D(12),
        )
        for i in range(0, 48, 12)
    ]

    def plan(s, c, v, old):
        return StopPlan(D(1), D(110) if s.in_position else None, None, 7 if s.in_position else None)

    result, _ = stop_run(monkeypatch, plan, source=(main, lower))
    old, _ = stop_run(monkeypatch, plan, source=(main, lower), contract="SECONDARY_SIGNALS@3")
    assert result["summary"]["sell_fills"] == 1 and result["summary"]["final_position_qty"] == "0"
    assert old["summary"]["sell_fills"] == 0


def test_detailed_equity_and_primary_drawdown_preserve_excursions(monkeypatch):
    _, lower = series()
    lower = lower[:48]
    lower[13] = replace(lower[13], high=D(201), close=D(200))
    lower[14] = replace(lower[14], low=D(99), close=D(100))
    main = [
        replace(
            lower[i],
            high=max(c.high for c in lower[i : i + 12]),
            low=min(c.low for c in lower[i : i + 12]),
            close=lower[i + 11].close,
            close_time_ms=lower[i + 11].close_time_ms,
            base_volume=D(12),
        )
        for i in range(0, 48, 12)
    ]
    result = run_script(monkeypatch, {0: "BUY"}, source=(main, lower))
    assert len(result["equity_secondary"]) == 48 and len(result["equity"]) == 4
    assert D(result["summary"]["max_drawdown_pct"]) > 40
    assert result["summary"]["max_drawdown_primary_pct"] == "0"


def test_volume_validation_is_versioned(monkeypatch):
    main, lower = series()
    lower[0] = replace(lower[0], base_volume=D(1000000))
    with pytest.raises(AppError, match="Volume base"):
        run_script(monkeypatch, {}, source=(main, lower))
    assert (
        run_script(monkeypatch, {}, source=(main, lower), contract="SECONDARY_SIGNALS@3")[
            "summary"
        ]["final_equity"]
        == "1000"
    )


def test_worker_publishes_new_contract_and_detailed_equity(client, store):
    main, lower, sess, body = setup_run(client)
    response = client.post(f"/api/v1/sessions/{sess['id']}/runs", json=body)
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["policy"]["secondary_contract"] == CONTRACT
    assert run["policy"]["secondary_cooldown_policy"] == "EXECUTED_BUY_MIN_INTERVAL@1"
    assert Worker(store).once()
    completed = client.get(f"/api/v1/runs/{run['id']}").json()
    assert completed["status"] == "completed", completed.get("error")
    detailed = client.get(f"/api/v1/runs/{run['id']}/series?kind=equity_secondary&limit=1000")
    assert detailed.status_code == 200 and len(detailed.json()["items"]) == lower["candle_count"]
    assert completed["summary"]["max_drawdown_primary_pct"] is not None
