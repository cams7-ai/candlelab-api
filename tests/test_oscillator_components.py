"""Independent numerical annexes and adversarial cases for causal oscillators."""

import json
import math
from dataclasses import replace
from decimal import Decimal as D, localcontext
from pathlib import Path
import pytest
from candlelab.domain.candles import parse_candles
from candlelab.domain.indicators.runtime import IndicatorGraph, resolve_indicator
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata
from candlelab.domain.errors import AppError
from test_tutorial import candles

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/report_oscillator_reference.json").read_text()
)
NEW_IDS = {case["id"] for case in REFERENCE["cases"]}


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: c["id"])
def test_values_and_warmup_match_independent_annex(case):
    graph = IndicatorGraph()
    data = parse_candles(REFERENCE["candles"], "1h", 1000)
    for i, c in enumerate(data):
        values = graph.read(case["id"], {}, c)
        for field, series in case["series"].items():
            expected = series[i]
            actual = values[field]
            if expected is None:
                assert actual is None, (i, field, actual)
            else:
                assert actual is not None, (i, field)
                assert math.isclose(float(actual), expected, rel_tol=1e-9, abs_tol=1e-8), (
                    i,
                    field,
                    actual,
                    expected,
                )


@pytest.mark.parametrize("key", sorted(NEW_IDS))
def test_prefix_causality_isolation_metadata_and_ambient_precision(key):
    data = parse_candles(REFERENCE["candles"], "1h", 1000)

    def calculate(rows, precision):
        with localcontext() as ctx:
            ctx.prec = precision
            graph = IndicatorGraph()
            return [graph.read(key, {}, c) for c in rows]

    full = calculate(data, 9)
    assert calculate(data, 70) == full
    assert calculate(data[:137], 9) == full[:137]
    request = AnalysisRequest(indicators=[{"key": "node", "indicator_id": key}])
    assert set(analysis_metadata(request)) == {"node__" + field for field in full[-1]}


def test_connors_requires_current_return_and_rank_prior_valid_returns():
    data = candles([100] * 110)
    graph = IndicatorGraph()
    result = [graph.read("CONNORS_RSI@1", {}, c)["value"] for c in data]
    assert result[:101] == [None] * 101
    assert math.isclose(float(result[101]), 100 / 3, abs_tol=1e-12)
    for prices in [range(100, 210), range(210, 100, -1)]:
        # Strict percentile rank varies with returns even for monotonic prices.
        graph = IndicatorGraph()
        values = [
            graph.read(
                "CONNORS_RSI@1", {"price_period": 2, "streak_period": 2, "rank_period": 2}, c
            )["value"]
            for c in candles(prices)
        ]
        assert all(value is None or D(0) <= value <= 100 for value in values)
        assert values[-1] is not None


def test_kama_seed_and_flat_recovery_are_explicit():
    graph = IndicatorGraph()
    result = [graph.read("KAMA@1", {}, c)["value"] for c in candles([100] * 30)]
    assert result[:10] == [None] * 10 and result[10:] == [D(100)] * 20


def test_flat_and_zero_range_outputs_are_not_invented():
    data = [replace(c, high=c.close, low=c.close, base_volume=D(0)) for c in candles([100] * 110)]
    expected = {
        "KAMA@1": {"value": D(100)},
        "FISHER@1": {"value": D(0), "signal": D(0)},
        "ULCER_INDEX@1": {"value": D(0)},
        "ULTIMATE_OSCILLATOR@1": {"value": None},
        "VORTEX@1": {"plus": None, "minus": None},
        "CHOPPINESS@1": {"value": None},
        "EASE_OF_MOVEMENT@1": {"value": None},
        "LSMA@1": {"value": D(100)},
        "MASS_INDEX@1": {"value": None},
        "TRUE_STRENGTH@1": {"value": None, "signal": None},
        "TREND_STRENGTH@1": {"value": None},
        "HISTORICAL_VOLATILITY@1": {"value": D(0)},
    }
    for key, wanted in expected.items():
        graph = IndicatorGraph()
        for c in data:
            observed = graph.read(key, {}, c)
        assert observed == wanted, (key, observed)


def test_regression_is_current_endpoint_not_future_forecast_and_trend_is_correlation():
    for prices, correlation in [(range(100, 130), D(1)), (range(130, 100, -1), D(-1))]:
        graph = IndicatorGraph()
        for c in candles(prices):
            average = graph.read("LSMA@1", {"period": 5}, c)["value"]
            trend = graph.read("TREND_STRENGTH@1", {"period": 5}, c)["value"]
            if average is not None:
                assert average == c.close
            if trend is not None:
                assert abs(trend - correlation) < D("1e-45")


def test_annualization_uses_interval_and_population_log_return_variance():
    minute = candles([100, 110, 100, 120, 100])
    hour = [
        replace(c, open_time_ms=(i + 1) * 3600000, close_time_ms=(i + 2) * 3600000 - 1)
        for i, c in enumerate(minute)
    ]
    values = []
    for rows in [minute, hour]:
        graph = IndicatorGraph()
        values.append(
            [graph.read("HISTORICAL_VOLATILITY@1", {"period": 3}, c)["value"] for c in rows]
        )
    assert values[0][:3] == [None] * 3
    with localcontext() as ctx:
        ctx.prec = 50
        assert abs(values[0][-1] / values[1][-1] - D(60).sqrt()) < D("1e-45")
    with pytest.raises(AppError):
        graph.read(
            "HISTORICAL_VOLATILITY@1",
            {"period": 3},
            replace(
                hour[-1],
                open_time_ms=hour[-1].open_time_ms + 7200000,
                close_time_ms=hour[-1].close_time_ms + 7200000,
            ),
        )


@pytest.mark.parametrize(
    "key,parameters",
    [
        ("KAMA@1", {"fast": 30, "slow": 2}),
        ("CHOPPINESS@1", {"period": 1}),
        ("LSMA@1", {"period": 1}),
        ("TREND_STRENGTH@1", {"period": 1}),
        ("ULTIMATE_OSCILLATOR@1", {"short": 7, "medium": 7}),
        ("COPPOCK@1", {"short_roc": 14}),
        ("KST@1", {"roc3": 30}),
        ("EASE_OF_MOVEMENT@1", {"scale": "0"}),
        ("CONNORS_RSI@1", {"rank_period": True}),
    ],
)
def test_invalid_parameters(key, parameters):
    with pytest.raises(AppError):
        resolve_indicator(key, parameters)


@pytest.mark.parametrize("key", sorted(NEW_IDS))
def test_http_worker_publishes_new_indicator_snapshot(client, store, rows, key):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    created = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={"indicators": [{"key": "osc", "indicator_id": key}]},
    )
    assert created.status_code == 202, created.text
    run = created.json()
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed", done
    assert done["summary"] is None and done["series_metadata"] == run["series_metadata"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators&limit=1000").json()[
        "items"
    ]
    assert len(points) == len(rows)
    assert all(set(p["values"]) == set(done["series_metadata"]) for p in points)


def test_first_values_and_distinct_strength_units():
    request = AnalysisRequest(
        indicators=[
            {"key": "trend", "indicator_id": "TREND_STRENGTH@1"},
            {"key": "true", "indicator_id": "TRUE_STRENGTH@1"},
            {"key": "hv", "indicator_id": "HISTORICAL_VOLATILITY@1"},
            {"key": "kama", "indicator_id": "KAMA@1"},
        ]
    )
    metadata = analysis_metadata(request)
    assert metadata["trend__value"]["bounds"] == [-1, 1]
    assert metadata["true__value"]["bounds"] == [-100, 100]
    assert metadata["trend__value"]["pane"] != metadata["true__value"]["pane"]
    assert metadata["hv__value"]["unit"] == "annualized_percent"
    assert metadata["kama__value"]["pane"] == "price"
