import hashlib
import json
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest

from candlelab.domain.engine import simulate
from candlelab.domain.errors import AppError
from candlelab.domain.report_strategies import TradingParameters
from candlelab.domain.secondary_signals import (
    CONTRACT,
    FAST_CONTRACT,
    SecondarySignals,
    simulate_secondary,
)
from candlelab.domain.secondary_snapshot import SecondarySnapshot
from candlelab.domain.strategy_types import Evaluation, Parameters
from candlelab.worker import Worker
from test_secondary_signals import series, setup_run


def cfg(interval="5m", **values):
    return SecondarySignals(
        dataset_id="source",
        interval=interval,
        trend_filter=False,
        confirmation_filter=False,
        body_filter=False,
        cooldown_filter=False,
        **values,
    )


def scripted(
    monkeypatch,
    script,
    *,
    fast=True,
    interval="5m",
    parameters=None,
    additions=False,
    cooldown=None,
    profile=None,
    end_policy="keep_open",
    primary=None,
    lower=None,
    trend=False,
    strategy_id="TEST",
):
    source_main, source_lower = series(interval)
    primary = primary if primary is not None else source_main
    lower = lower if lower is not None else source_lower
    captured = []

    class Strategy:
        def __init__(self, p):
            self.index = -1
            self.p = p

        def on_close(self, c):
            self.index += 1
            item = script.get(self.index)
            side, order = item if isinstance(item, tuple) else (item, None)
            return Evaluation(
                {}, self.index + 1 >= getattr(self.p, "warmup_bars", 0), side, "TEST", order
            )

    def factory(p):
        captured.append(p)
        return Strategy(p)

    monkeypatch.setattr(
        "candlelab.domain.primary_execution.resolve",
        lambda *a: (
            SimpleNamespace(factory=factory, allows_position_additions=additions),
            parameters or Parameters(),
        ),
    )
    config = cfg(interval, execute_on_secondary=fast, context_period=2)
    config = config.model_copy(
        update=dict(
            trend_filter=trend, cooldown_filter=cooldown is not None, cooldown_bars=cooldown or 0
        )
    )
    result = simulate_secondary(
        primary,
        strategy_id,
        {},
        D(1000),
        D(".001"),
        D(".000001"),
        secondary_candles=lower,
        secondary_config=config.model_dump(),
        base_runner=simulate,
        profile=profile,
        end_policy=end_policy,
    )
    return result, primary, lower, captured


def fills(result):
    return [e for e in result["events"] if e["kind"] == "fill"]


def test_default_remains_primary_and_false_is_not_added_to_snapshots():
    config = cfg()
    assert config.execute_on_secondary is False
    assert "execute_on_secondary" not in config.model_dump()
    assert (
        "execute_on_secondary"
        not in config.model_copy(update={"execute_on_secondary": False}).model_dump()
    )
    source = dict(id="source", interval="5m", content_hash="hash")
    assert SecondarySnapshot.capture(source, config).contract == CONTRACT
    fast = SecondarySnapshot.capture(
        source, config.model_copy(update={"execute_on_secondary": True})
    )
    assert fast.contract == FAST_CONTRACT
    assert SecondarySnapshot.from_policy(fast.policy_fields()) == fast


def test_v4_complete_result_and_serialized_config_are_preserved():
    main, lower = series()
    config = SecondarySignals(
        dataset_id="source",
        interval="5m",
        context_period=2,
        confirmations=1,
        cooldown_bars=0,
        min_body_ratio="0",
        warmup_basis="secondary",
    )
    frozen = json.loads(
        (Path(__file__).parent / "fixtures/secondary_v4_before_fast.json").read_text()
    )
    assert config.model_dump_json() == frozen["config_json"]
    result = simulate_secondary(
        main,
        "TV_BAR_UP_DOWN@1",
        {"warmup_bars": 2},
        D(1000),
        D(".001"),
        D(".000001"),
        secondary_candles=lower,
        secondary_config=config.model_dump(),
        base_runner=simulate,
    )
    assert (
        hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
        == frozen["result_sha256"]
    )


@pytest.mark.parametrize("value", [1, "true", None])
def test_fast_option_requires_a_strict_boolean(value):
    with pytest.raises(ValueError):
        cfg(execute_on_secondary=value)


@pytest.mark.parametrize("interval", ["1m", "3m", "5m", "15m", "30m"])
def test_fast_fills_only_on_next_secondary_open_and_keeps_primary_chart_anchors(
    monkeypatch, interval
):
    result, main, lower, _ = scripted(monkeypatch, {0: "BUY", 2: "SELL"}, interval=interval)
    assert [e["occurred_at_ms"] for e in fills(result)] == [
        lower[1].open_time_ms,
        lower[3].open_time_ms,
    ]
    assert fills(result)[0]["occurred_at_ms"] == lower[0].close_time_ms + 1
    assert all(e["open_time_ms"] in {c.open_time_ms for c in main} for e in fills(result))
    assert [e["execution_open_time_ms"] for e in fills(result)] == [
        lower[1].open_time_ms,
        lower[3].open_time_ms,
    ]
    assert len(result["equity"]) == len(main)
    assert len(result["equity_secondary"]) == len(lower)
    assert result["summary"]["closed_trades"] == 1


def test_disabling_fast_preserves_the_primary_open(monkeypatch):
    result, main, _, _ = scripted(monkeypatch, {0: "BUY"}, fast=False)
    assert fills(result)[0]["occurred_at_ms"] == main[1].open_time_ms


def test_fast_preserves_primary_aligned_warmup_and_closed_context(monkeypatch):
    parameters = TradingParameters(warmup_bars=2)
    result, main, lower, captured = scripted(
        monkeypatch, {i: "BUY" for i in range(96)}, parameters=parameters, trend=True
    )
    assert captured[0].warmup_bars == 24
    assert parameters.warmup_bars == 2
    assert fills(result)[0]["occurred_at_ms"] == lower[24].open_time_ms == main[2].open_time_ms


def test_fast_prefix_is_causal(monkeypatch):
    script = {0: "BUY", 13: "SELL", 26: "BUY", 37: "SELL", 50: "BUY"}
    full, main, lower, _ = scripted(monkeypatch, script)
    prefix, _, _, _ = scripted(monkeypatch, script, primary=main[:4], lower=lower[:48])
    assert [e for e in fills(full) if e["occurred_at_ms"] <= main[3].close_time_ms] == fills(prefix)
    assert full["equity_secondary"][:48] == prefix["equity_secondary"]


def test_fast_protection_exits_at_next_secondary_open(monkeypatch):
    result, _, lower, _ = scripted(
        monkeypatch,
        {0: "BUY", 1: "BUY"},
        profile=dict(slippage_bps="0", allocation_pct="100", min_notional="0", stop_loss_pct="0.1"),
    )
    assert [e["occurred_at_ms"] for e in fills(result)] == [
        lower[1].open_time_ms,
        lower[2].open_time_ms,
    ]
    assert fills(result)[1]["reason"] == "PROTECTIVE_STOP"
    assert fills(result)[1]["price"] == str(lower[2].open)


def test_fast_cooldown_uses_successful_fills_and_exact_secondary_boundary(monkeypatch):
    result, _, lower, _ = scripted(
        monkeypatch,
        {i: ("BUY", {"installments": 10}) for i in range(4)},
        additions=True,
        cooldown=3,
    )
    assert [e["occurred_at_ms"] for e in fills(result)] == [
        lower[1].open_time_ms,
        lower[4].open_time_ms,
    ]
    assert any(e.get("reason") == "SECONDARY_COOLDOWN" for e in result["events"])


def test_fast_trigger_is_checked_at_open_not_at_candle_high(monkeypatch):
    result, _, _, _ = scripted(monkeypatch, {0: ("BUY", {"trigger_price": "102"})})
    assert fills(result) == []
    assert any(e.get("reason") == "SECONDARY_OPEN_TRIGGER_NOT_MET" for e in result["events"])


def test_fast_liquidates_at_final_secondary_open_and_blocks_new_entries(monkeypatch):
    result, main, lower, _ = scripted(
        monkeypatch, {i: "BUY" for i in range(96)}, end_policy="liquidate"
    )
    assert fills(result)[-1]["occurred_at_ms"] == lower[-1].open_time_ms > main[-1].open_time_ms
    assert fills(result)[-1]["reason"] == "END_LIQUIDATION"
    assert result["summary"]["final_position_qty"] == "0"


def test_fast_never_fills_without_a_future_secondary_open(monkeypatch):
    result, _, _, _ = scripted(monkeypatch, {95: "BUY"})
    assert fills(result) == []
    assert any(e.get("reason") == "NO_FUTURE_SECONDARY_OPEN" for e in result["events"])


@pytest.mark.parametrize(
    "daily_limit,expected,reason",
    [
        (100, 2, "MAX_POSITION_ENTRIES"),
        (1, 1, "DAILY_FILL_LIMIT"),
    ],
)
def test_fast_greedy_preserves_native_risk_limits(monkeypatch, daily_limit, expected, reason):
    parameters = SimpleNamespace(
        slippage_bps="5",
        min_notional="5",
        end_policy="keep_open",
        tick="1",
        stop_ticks=1000000,
        target_ticks=1000000,
        entry_budget_pct="10",
        max_entries=2,
        max_daily_fills=daily_limit,
    )
    result, _, _, _ = scripted(
        monkeypatch,
        {i: "BUY" for i in range(5)},
        parameters=parameters,
        additions=True,
        strategy_id="TV_GREEDY@1",
    )
    assert result["summary"]["buy_fills"] == expected
    assert any(e.get("reason") == reason for e in result["events"])


@pytest.mark.parametrize(
    "key,value",
    [
        ("secondary_contract", CONTRACT),
        ("secondary_execution_interval", "1h"),
        ("secondary_execution_contract", "PRIMARY_NEXT_OPEN@1"),
        ("secondary_end_policy", "LIQUIDATE_FINAL_PRIMARY_OPEN@1"),
    ],
)
def test_fast_snapshot_rejects_inconsistent_clock(key, value):
    policy = SecondarySnapshot.capture(
        dict(id="source", interval="5m", content_hash="hash"), cfg(execute_on_secondary=True)
    ).policy_fields()
    policy[key] = value
    with pytest.raises(AppError):
        SecondarySnapshot.from_policy(policy)


def test_explicit_old_contract_cannot_enable_fast_execution():
    main, lower = series()
    with pytest.raises(AppError):
        simulate_secondary(
            main,
            "TV_BAR_UP_DOWN@1",
            {},
            D(1000),
            D(".001"),
            D(".000001"),
            secondary_candles=lower,
            secondary_config=cfg(execute_on_secondary=True).model_dump(),
            secondary_contract=CONTRACT,
            base_runner=simulate,
        )


@pytest.mark.parametrize("interval", ["1m", "3m", "5m", "15m", "30m"])
def test_fast_api_worker_policy_idempotency_and_detailed_series(client, store, interval):
    primary, source, sess, body = setup_run(client, interval)
    url = f"/api/v1/sessions/{sess['id']}/runs"
    original = client.post(url, json=body, headers={"Idempotency-Key": "clock"}).json()
    body["secondary_signals"]["execute_on_secondary"] = True
    assert client.post(url, json=body, headers={"Idempotency-Key": "clock"}).status_code == 409
    response = client.post(url, json=body, headers={"Idempotency-Key": "fast"})
    assert response.status_code == 202, response.text
    run = response.json()
    policy = run["policy"]
    assert policy["secondary_contract"] == FAST_CONTRACT
    assert policy["secondary_execution_interval"] == interval
    assert policy["secondary_execution_contract"] == "SECONDARY_NEXT_OPEN@1"
    assert policy["secondary_end_policy"] == "LIQUIDATE_FINAL_SECONDARY_OPEN@1"
    assert policy["execution_policy"].endswith("+SECONDARY_NEXT_OPEN@1")
    assert original["policy"]["secondary_contract"] == CONTRACT
    assert (
        client.post(url, json=body, headers={"Idempotency-Key": "fast"}).json()["id"] == run["id"]
    )
    worker = Worker(store)
    assert worker.once() and worker.once()
    completed = client.get(f"/api/v1/runs/{run['id']}").json()
    assert completed["status"] == "completed", completed.get("error")
    assert client.get(f"/api/v1/runs/{run['id']}/series?kind=equity_secondary").status_code == 200


def test_quarterly_fast_run_preserves_clock_and_liquidates(client, store):
    _, source, sess, body = setup_run(client)
    body["secondary_signals"]["execute_on_secondary"] = True
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/quarterly-runs",
        json=body,
        headers={"Idempotency-Key": "fast-quarter"},
    )
    assert response.status_code == 202, response.text
    run = response.json()["items"][0]["run"]
    assert run["policy"]["secondary_contract"] == FAST_CONTRACT
    assert run["policy"]["secondary_execution_interval"] == "5m"
    assert Worker(store).once()
    completed = client.get(f"/api/v1/runs/{run['id']}").json()
    assert completed["status"] == "completed", completed.get("error")
    assert completed["summary"]["final_position_qty"] == "0"


def test_fast_mode_rejects_an_additional_intrabar_clock(client):
    _, source, sess, body = setup_run(client)
    body["secondary_signals"]["execute_on_secondary"] = True
    body["execution"] = {"intrabar_dataset_id": source["id"]}
    assert client.post(f"/api/v1/sessions/{sess['id']}/runs", json=body).status_code == 422
