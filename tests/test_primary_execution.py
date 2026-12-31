from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from candlelab.domain.engine import simulate
from candlelab.domain.strategy_types import Evaluation, Parameters
from candlelab.domain.secondary_signals import simulate_secondary, SecondarySignals
from test_secondary_signals import series, setup_run
from candlelab.worker import Worker


def run_script(
    monkeypatch,
    script,
    *,
    profile=None,
    end_policy="keep_open",
    source=None,
    strategy_id="TEST",
    strategy_parameters=None,
):
    main, lower = source or series()

    class Strategy:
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
            SimpleNamespace(factory=lambda p: Strategy()),
            strategy_parameters if strategy_parameters is not None else Parameters(),
        ),
    )
    kwargs = {"profile": profile} if profile is not None else {}
    return simulate_secondary(
        main,
        strategy_id,
        {},
        D(1000),
        D("0.001"),
        D("0.000001"),
        secondary_candles=lower,
        secondary_config=SecondarySignals(
            dataset_id="source",
            interval="5m",
            context_period=2,
            confirmations=1,
            cooldown_bars=0,
            min_body_ratio="0",
        ).model_dump(),
        base_runner=simulate,
        end_policy=end_policy,
        **kwargs,
    )


def test_signal_at_0215_fills_at_0300_and_sell_waits_until_0400(monkeypatch):
    main, lower = series()
    result = run_script(monkeypatch, {26: "BUY", 37: "SELL"})
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    signals = {e["id"]: e for e in result["events"] if e["kind"] == "signal"}
    assert [e["occurred_at_ms"] for e in fills] == [main[3].open_time_ms, main[4].open_time_ms]
    assert fills[0]["price"] == str(main[3].open)
    assert fills[1]["price"] == str(main[4].open)
    assert signals[fills[0]["signal_id"]]["occurred_at_ms"] == lower[26].close_time_ms
    assert signals[fills[0]["signal_id"]]["valid_open_time_ms"] == main[3].open_time_ms
    assert all(e["time_resolution"] == "OPEN" for e in fills)
    assert all(e["open_time_ms"] == e["occurred_at_ms"] for e in fills)
    assert len(result["indicators"]) == len(main)
    s = result["summary"]
    assert D(s["final_equity"]) - D(s["initial_equity"]) == D(s["realized_pnl"]) + D(
        s["unrealized_pnl"]
    )
    assert len([r for r in result["ledger"] if r["kind"] == "FILL"]) == 2


def test_duplicate_buy_does_not_duplicate_orders_and_opposite_cancels(monkeypatch):
    main, _ = series()
    result = run_script(monkeypatch, {26: "BUY", 27: "BUY", 28: "SELL", 29: "BUY", 37: "SELL"})
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    skips = [e for e in result["events"] if e["kind"] == "skipped"]
    assert [e["occurred_at_ms"] for e in fills] == [main[3].open_time_ms, main[4].open_time_ms]
    assert {e["reason"] for e in skips} == {"PENDING_PRIMARY_ORDER", "SIGNAL_CANCELLED_BY_OPPOSITE"}
    for signal in [e for e in result["events"] if e["kind"] == "signal"]:
        assert sum(e.get("signal_id") == signal["id"] for e in result["events"]) == 1


def test_cancelled_buy_is_never_executed(monkeypatch):
    result = run_script(monkeypatch, {26: "BUY", 28: "SELL"})
    assert not any(e["kind"] == "fill" for e in result["events"])
    assert result["summary"]["final_equity"] == "1000"


def test_no_future_primary_open_does_not_manufacture_fill(monkeypatch):
    result = run_script(monkeypatch, {94: "BUY"})
    assert not any(e["kind"] == "fill" for e in result["events"])
    assert any(e.get("reason") == "NO_FUTURE_PRIMARY_OPEN" for e in result["events"])


def test_signal_on_final_secondary_close_fills_on_exact_next_primary_boundary(monkeypatch):
    main, lower = series()
    result = run_script(monkeypatch, {35: "BUY"})
    fill = next(e for e in result["events"] if e["kind"] == "fill")
    assert fill["occurred_at_ms"] == main[3].open_time_ms == lower[35].close_time_ms + 1


def test_protection_waits_for_primary_open_and_has_priority(monkeypatch):
    main, _ = series()
    result = run_script(
        monkeypatch,
        {26: "BUY", 38: "BUY"},
        profile={
            "stop_loss_pct": "0",
            "take_profit_pct": "1",
            "end_policy": "keep_open",
        },
    )
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert len(fills) == 2
    assert fills[1]["reason"] == "TAKE_PROFIT"
    assert fills[1]["occurred_at_ms"] == main[4].open_time_ms
    assert all(e["occurred_at_ms"] in {c.open_time_ms for c in main} for e in fills)


def test_end_liquidation_uses_final_primary_open_not_last_close(monkeypatch):
    main, _ = series()
    result = run_script(monkeypatch, {26: "BUY", 94: "BUY"}, end_policy="liquidate")
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert len(fills) == 2
    assert fills[-1]["reason"] == "END_LIQUIDATION"
    assert fills[-1]["occurred_at_ms"] == main[-1].open_time_ms
    assert result["summary"]["final_position_qty"] == "0"


@pytest.mark.parametrize(
    "order,reason",
    [
        ({"limit_price": "1"}, "PRIMARY_OPEN_LIMIT_NOT_MET"),
        ({"trigger_price": "9999"}, "PRIMARY_OPEN_TRIGGER_NOT_MET"),
    ],
)
def test_nonmarket_orders_cannot_fill_using_later_primary_extrema(monkeypatch, order, reason):
    result = run_script(monkeypatch, {26: ("BUY", order)})
    assert not any(e["kind"] == "fill" for e in result["events"])
    assert any(e.get("reason") == reason for e in result["events"])


def test_new_worker_policy_is_versioned_and_old_snapshot_stays_replayable(client, store):
    primary, source, sess, body = setup_run(client)
    response = client.post(f"/api/v1/sessions/{sess['id']}/runs", json=body)
    new = response.json()
    assert new["policy"]["secondary_contract"] == "SECONDARY_SIGNALS@4"
    assert new["policy"]["execution_policy"].endswith("+PRIMARY_NEXT_OPEN@1")
    assert new["policy"]["secondary_execution_interval"] == "1h"
    assert Worker(store).once()
    assert client.get(f"/api/v1/runs/{new['id']}").json()["status"] == "completed"
    old_policy = dict(
        new["policy"],
        secondary_contract="SECONDARY_SIGNALS@1",
        execution_policy=new["policy"]["execution_policy"].replace(
            "PRIMARY_NEXT_OPEN@1", "SECONDARY_NEXT_OPEN@1"
        ),
    )
    from candlelab.domain.secondary_snapshot import SecondarySnapshot

    assert SecondarySnapshot.from_policy(old_policy).contract == "SECONDARY_SIGNALS@1"


def test_future_candles_do_not_change_past_decisions_or_fills(monkeypatch):
    from dataclasses import replace

    main, lower = series()
    script = {26: "BUY", 37: "SELL", 63: "BUY"}
    full = run_script(monkeypatch, script)
    changed = [
        c
        if i < 60
        else replace(c, open=c.open + 50, high=c.high + 50, low=c.low + 50, close=c.close + 50)
        for i, c in enumerate(lower)
    ]
    changed_main = [
        replace(
            main[i // 12],
            open=changed[i].open,
            high=max(c.high for c in changed[i : i + 12]),
            low=min(c.low for c in changed[i : i + 12]),
            close=changed[i + 11].close,
        )
        for i in range(0, len(changed), 12)
    ]
    altered = run_script(monkeypatch, script, source=(changed_main, changed))
    cutoff = main[5].open_time_ms

    def past(result):
        return [e for e in result["events"] if e["occurred_at_ms"] < cutoff]

    assert past(full) == past(altered)


def test_daily_risk_detected_on_secondary_waits_for_primary_open(monkeypatch):
    from dataclasses import replace

    main, lower = series()
    lower[37] = replace(lower[37], low=D(99), close=D(100))
    main[3] = replace(main[3], low=D(99))
    from candlelab.domain.primary_execution import simulate_primary_execution
    from candlelab.domain.secondary_signals import SecondarySignals

    class Strategy:
        def __init__(self):
            self.index = -1

        def on_close(self, c):
            self.index += 1
            return Evaluation({}, True, "BUY" if self.index in (26, 38, 50) else None, "TEST")

    p = SimpleNamespace(
        slippage_bps="5",
        min_notional="5",
        allocation_pct="95",
        daily_loss_pct="1",
        end_policy="keep_open",
    )
    monkeypatch.setattr(
        "candlelab.domain.primary_execution.resolve",
        lambda *a: (
            SimpleNamespace(factory=lambda p: Strategy()),
            p,
        ),
    )
    result = simulate_primary_execution(
        main,
        lower,
        "TV_BAR_UP_DOWN@1",
        {},
        D(1000),
        D("0.001"),
        D("0.000001"),
        config=SecondarySignals(
            dataset_id="source",
            interval="5m",
            context_period=2,
            confirmations=1,
            cooldown_bars=0,
            min_body_ratio="0",
        ),
    )
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert [e["occurred_at_ms"] for e in fills] == [main[3].open_time_ms, main[4].open_time_ms]
    assert fills[-1]["reason"] == "DAILY_LOSS_EXIT"
    assert any(e.get("reason") == "DAILY_LOSS_BLOCK" for e in result["events"])


def test_idempotency_never_reuses_legacy_execution_for_a_new_clock(client, store):
    from candlelab.infrastructure.store import digest

    primary, source, sess, body = setup_run(client)
    url = f"/api/v1/sessions/{sess['id']}/runs"
    headers = {"Idempotency-Key": "same-request-different-clock"}
    run = client.post(url, json=body, headers=headers).json()
    legacy_policy = dict(run["policy"], secondary_contract="SECONDARY_SIGNALS@1")
    legacy_policy["execution_policy"] = legacy_policy["execution_policy"].replace(
        "PRIMARY_NEXT_OPEN@1", "SECONDARY_NEXT_OPEN@1"
    )
    legacy_hash = digest(
        dict(
            strategy_id=run["strategy_id"],
            parameters=run["parameters"],
            secondary_signals=legacy_policy["secondary_signals"],
            secondary_content_hash=legacy_policy["secondary_content_hash"],
        )
    )
    store.db.runs.update_one(
        {"id": run["id"]}, {"$set": {"policy": legacy_policy, "request_hash": legacy_hash}}
    )
    assert Worker(store).once()
    legacy = client.get(f"/api/v1/runs/{run['id']}").json()
    assert legacy["status"] == "completed", legacy.get("error")
    assert legacy["policy"]["secondary_contract"] == "SECONDARY_SIGNALS@1"
    assert client.post(url, json=body, headers=headers).status_code == 409
    fresh = client.post(url, json=body, headers={"Idempotency-Key": "new-clock"})
    assert fresh.status_code == 202
    assert fresh.json()["id"] != run["id"]
    assert fresh.json()["policy"]["secondary_contract"] == "SECONDARY_SIGNALS@4"


@pytest.mark.parametrize("first_stop", [False, True])
def test_stop_supersedes_pending_target_but_is_never_downgraded(monkeypatch, first_stop):
    from dataclasses import replace

    main, lower = series()
    affected = 36 if first_stop else 37
    lower[affected] = replace(lower[affected], low=D(99))
    main[3] = replace(main[3], low=D(99))
    result = run_script(
        monkeypatch,
        {26: "BUY"},
        source=(main, lower),
        profile={"stop_loss_pct": "1", "take_profit_pct": "1", "end_policy": "keep_open"},
    )
    events = result["events"]
    fills = [e for e in events if e["kind"] == "fill"]
    assert len(fills) == 2
    assert fills[-1]["reason"] == "PROTECTIVE_STOP"
    assert fills[-1]["occurred_at_ms"] == main[4].open_time_ms
    stop_signal = next(
        e for e in events if e["kind"] == "signal" and e["reason"] == "PROTECTIVE_STOP"
    )
    assert fills[-1]["signal_id"] == stop_signal["id"]
    replacements = [e for e in events if e.get("reason") == "RISK_EXIT_REPLACED"]
    assert len(replacements) == (0 if first_stop else 1)
    if replacements:
        target = next(e for e in events if e["kind"] == "signal" and e["reason"] == "TAKE_PROFIT")
        assert replacements[0]["signal_id"] == target["id"]
        assert replacements[0]["occurred_at_ms"] == stop_signal["occurred_at_ms"]
        assert target["occurred_at_ms"] < stop_signal["occurred_at_ms"]
    for signal in [e for e in events if e["kind"] == "signal"]:
        assert sum(e.get("signal_id") == signal["id"] for e in events) == 1


def test_daily_loss_supersedes_target_and_cannot_be_downgraded_after_recovery(monkeypatch):
    from dataclasses import replace

    main, lower = series()
    lower[37] = replace(lower[37], low=D(99), close=D(100))
    main[3] = replace(main[3], low=D(99))
    result = run_script(
        monkeypatch,
        {26: "BUY"},
        source=(main, lower),
        strategy_id="TV_BAR_UP_DOWN@1",
        strategy_parameters=SimpleNamespace(daily_loss_pct="1"),
        profile={"stop_loss_pct": "1", "take_profit_pct": "1", "end_policy": "keep_open"},
    )
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert len(fills) == 2
    assert fills[-1]["reason"] == "DAILY_LOSS_EXIT"
    assert fills[-1]["occurred_at_ms"] == main[4].open_time_ms
    assert len([e for e in result["events"] if e.get("reason") == "RISK_EXIT_REPLACED"]) == 1


def test_terminal_liquidation_does_not_mask_a_protective_stop(monkeypatch):
    from dataclasses import replace

    main, lower = series()
    lower[72] = replace(lower[72], low=D(99))
    main[6] = replace(main[6], low=D(99))
    result = run_script(
        monkeypatch,
        {62: "BUY"},
        source=(main, lower),
        profile={"stop_loss_pct": "1", "take_profit_pct": "0", "end_policy": "liquidate"},
    )
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert len(fills) == 2
    assert fills[-1]["reason"] == "PROTECTIVE_STOP"
    assert fills[-1]["occurred_at_ms"] == main[-1].open_time_ms
    assert result["summary"]["final_position_qty"] == "0"
