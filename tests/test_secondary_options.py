from dataclasses import replace
from decimal import Decimal as D

import pytest

from candlelab.domain.secondary_signals import (
    SecondarySignals,
    SecondarySignalFilter,
    simulate_secondary,
)
from candlelab.domain.engine import simulate
from candlelab.compare_secondary import compare_secondary, comparison_cases, render_report, FILTERS
from test_secondary_signals import AlwaysBuy, series, setup_run
from candlelab.worker import Worker


def test_filters_can_be_disabled_individually_without_bypassing_position_control():
    main, lower = series()
    config = SecondarySignals(
        dataset_id="source",
        interval="5m",
        trend_filter=False,
        confirmation_filter=False,
        body_filter=False,
        cooldown_filter=False,
    )
    strategy = SecondarySignalFilter(AlwaysBuy(), main, config)
    assert strategy.on_close(lower[0]).side == "BUY"  # no hidden context warmup
    assert strategy.on_close(lower[1]).side == "BUY"  # no hidden cooldown
    strategy.on_fill("BUY", lower[1].open)
    assert strategy.on_close(lower[2]).side is None  # still no duplicate position
    guarded = SecondarySignalFilter(
        AlwaysBuy(), main, config.model_copy(update={"trend_filter": True})
    )
    assert guarded.on_close(lower[0]).reason == "SECONDARY_CONTEXT_WARMUP"


def test_disabled_body_filter_does_not_disable_confirmation():
    main, lower = series()
    config = SecondarySignals(
        dataset_id="source", interval="5m", trend_filter=False, body_filter=False, confirmations=2
    )
    strategy = SecondarySignalFilter(AlwaysBuy(), main, config)
    assert strategy.on_close(lower[0]).reason == "SECONDARY_CONFIRMATION"
    assert strategy.on_close(replace(lower[1], high=D(1000), low=D(0))).side == "BUY"


def test_aligned_warmup_is_persisted_and_input_parameters_are_not_rescaled(client, store):
    _, _, sess, body = setup_run(client)
    body.update(strategy_id="TV_BAR_UP_DOWN@1", parameters={"warmup_bars": 240})
    body["secondary_signals"].update(warmup_basis="primary", trend_filter=False)
    response = client.post(f"/api/v1/sessions/{sess['id']}/runs", json=body)
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["parameters"]["warmup_bars"] == 240
    assert run["policy"]["secondary_effective_warmup_bars"] == "2880"
    assert run["policy"]["secondary_contract"] == "SECONDARY_SIGNALS@4"
    assert (
        SecondarySignals.model_validate_json(run["policy"]["secondary_signals"]).trend_filter
        is False
    )
    assert Worker(store).once()
    result = client.get(f"/api/v1/runs/{run['id']}").json()
    assert result["status"] == "completed"
    assert result["summary"]["buy_fills"] == 0
    assert result["parameters"]["warmup_bars"] == 240


def test_previous_contract_ignores_new_controls_and_preserves_secondary_warmup():
    main, lower = series()
    parameters = {"warmup_bars": 2}
    config = SecondarySignals(
        dataset_id="source",
        interval="5m",
        context_period=2,
        confirmations=1,
        cooldown_bars=0,
        min_body_ratio="0",
    )
    args = (main, "TV_BAR_UP_DOWN@1", parameters, D(1000), D("0.001"), D("0.000001"))
    expected = simulate_secondary(
        *args,
        secondary_candles=lower,
        secondary_config=config.model_copy(update={"warmup_basis": "secondary"}).model_dump(),
        secondary_contract="SECONDARY_SIGNALS@3",
        base_runner=simulate,
    )
    actual = simulate_secondary(
        *args,
        secondary_candles=lower,
        secondary_config=config.model_copy(update={key: False for key in FILTERS}).model_dump(),
        secondary_contract="SECONDARY_SIGNALS@2",
        base_runner=simulate,
    )
    assert actual["summary"] == expected["summary"]
    assert actual["events"] == expected["events"]
    assert parameters == {"warmup_bars": 2}
    aligned = simulate_secondary(
        *args, secondary_candles=lower, secondary_config=config.model_dump(), base_runner=simulate
    )
    assert all(
        e["occurred_at_ms"] >= main[1].close_time_ms
        for e in aligned["events"]
        if e["kind"] == "signal"
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("warmup_basis", "hours"),
        ("trend_filter", "false"),
        ("body_filter", 0),
        ("confirmation_filter", 1),
    ],
)
def test_new_controls_are_strictly_validated(client, key, value):
    _, _, sess, body = setup_run(client)
    body["secondary_signals"][key] = value
    assert client.post(f"/api/v1/sessions/{sess['id']}/runs", json=body).status_code == 422


def test_fixed_comparison_resets_portfolios_and_does_not_select_a_winner():
    main, lower = series()
    config = SecondarySignals(dataset_id="source", interval="5m", context_period=2, confirmations=1)
    report = compare_secondary(
        main,
        lower,
        {"warmup_bars": 2, "end_policy": "keep_open"},
        config,
        initial_cash=D(1000),
        fee_rate=D("0.001"),
        quantity_step=D("0.000001"),
    )
    assert len(comparison_cases(config)) == 8
    assert len(report["results"]) == 22
    assert "winner" not in report
    assert report["calibration_bars"] + report["validation_bars"] == report["post_warmup_bars"]
    assert all(item["summary"]["initial_cash"] == "1000" for item in report["results"])
    assert "não é validação independente fora da amostra" in render_report(report)


def test_future_candles_do_not_change_calibration_results():
    main, lower = series()
    config = SecondarySignals(dataset_id="source", interval="5m", context_period=2, confirmations=1)
    kwargs = dict(initial_cash=D(1000), fee_rate=D("0.001"), quantity_step=D("0.000001"))
    original = compare_secondary(main, lower, {"warmup_bars": 2}, config, **kwargs)
    split = 2 + original["calibration_bars"]
    changed = [
        c
        if i < split * 12
        else replace(c, open=c.open + 10, high=c.high + 10, low=c.low + 10, close=c.close + 10)
        for i, c in enumerate(lower)
    ]
    changed_main = [
        replace(
            c,
            open=changed[i * 12].open,
            high=max(x.high for x in changed[i * 12 : (i + 1) * 12]),
            low=min(x.low for x in changed[i * 12 : (i + 1) * 12]),
            close=changed[(i + 1) * 12 - 1].close,
        )
        for i, c in enumerate(main)
    ]
    result = compare_secondary(changed_main, changed, {"warmup_bars": 2}, config, **kwargs)
    assert [r for r in original["results"] if r["window"] == "calibração retrospectiva"] == [
        r for r in result["results"] if r["window"] == "calibração retrospectiva"
    ]


def test_comparison_preserves_exact_money_precision_beyond_default_decimal_context():
    from candlelab.compare_secondary import _net_pnl

    assert (
        _net_pnl({"final_equity": "1000000000000000000000000000000.0001"}, D(1))
        == "999999999999999999999999999999.0001"
    )
