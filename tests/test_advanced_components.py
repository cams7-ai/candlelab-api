"""Independent annexes and edge cases for the advanced indicator expansion."""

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
    (Path(__file__).parent / "fixtures/report_advanced_reference.json").read_text()
)
NEW_IDS = {case["id"] for case in REFERENCE["cases"]}


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: f"{c['id']}-{c['report_id']}")
def test_default_values_and_warmup_match_independent_annex(case):
    graph = IndicatorGraph()
    data = parse_candles(REFERENCE["candles"], "1h", 1000)
    for i, c in enumerate(data):
        values = graph.read(case["id"], {}, c)
        for field, series in case["series"].items():
            expected, actual = series[i], values[field]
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
def test_causal_prefix_isolation_metadata_and_precision(key):
    data = parse_candles(REFERENCE["candles"], "1h", 1000)

    def calculate(rows, precision):
        with localcontext() as ctx:
            ctx.prec = precision
            graph = IndicatorGraph()
            return [graph.read(key, {}, c) for c in rows]

    full = calculate(data, 9)
    assert calculate(data, 70) == full
    assert calculate(data[:71], 9) == full[:71]
    metadata = analysis_metadata(AnalysisRequest(indicators=[dict(key="node", indicator_id=key)]))
    assert set(metadata) == {"node__" + field for field in full[-1]}


def test_spearman_ties_use_average_ranks_not_untied_shortcut():
    graph = IndicatorGraph()
    data = candles([100, 100, 101])
    observed = [graph.read("RCI@1", {"period": 3}, c)["value"] for c in data]
    assert observed[:2] == [None, None]
    with localcontext() as ctx:
        ctx.prec = 50
        assert abs(observed[-1] - D(100) * D(3).sqrt() / 2) < D("1e-45")
    graph = IndicatorGraph()
    assert [graph.read("RCI@1", {"period": 3}, c)["value"] for c in candles([100, 101, 100])][
        -1
    ] == 0
    for prices, expected in [(range(100, 120), D(100)), (range(120, 100, -1), D(-100))]:
        graph = IndicatorGraph()
        assert [graph.read("RCI@1", {"period": 5}, c)["value"] for c in candles(prices)][
            -1
        ] == expected


def test_flat_cases_have_explicit_null_and_seed_policies():
    data = [replace(c, high=c.close, low=c.close, base_volume=D(0)) for c in candles([100] * 80)]
    expected = {
        "STOCH_RSI@1": {"k": None, "d": None},
        "MCGINLEY@1": {"value": D(100)},
        "RCI@1": {"value": None},
        "RCI_RIBBON@1": {"short": None, "medium": None, "long": None},
        "KLINGER@1": {"value": D(0), "signal": D(0)},
        "STOCHASTIC_MOMENTUM@1": {"value": None, "signal": None},
        "SMI_ERGODIC@1": {"value": None, "signal": None, "histogram": None},
        "RELATIVE_VIGOR@1": {"value": None, "signal": None},
        "RELATIVE_VOLATILITY@1": {"value": None},
        "MEDIAN_BANDS@1": {"median": D(100), "ema": D(100), "upper": D(100), "lower": D(100)},
    }
    for key, wanted in expected.items():
        graph = IndicatorGraph()
        for c in data:
            observed = graph.read(key, {}, c)
        assert observed == wanted, (key, observed)


def test_median_even_and_odd_windows_are_hl2_not_close():
    data = [
        replace(c, high=D(v + 2), low=D(v - 2))
        for c, v in zip(candles([101, 105, 103]), [100, 104, 102])
    ]
    graph = IndicatorGraph()
    values = [
        graph.read(
            "MEDIAN_BANDS@1", {"period": 2, "ema_period": 1, "atr_period": 1, "multiplier": "0"}, c
        )
        for c in data
    ]
    assert values[0] == dict(median=None, ema=None, upper=None, lower=None)
    assert values[1] == dict(median=D(102), ema=D(102), upper=D(102), lower=D(102))
    assert values[2]["median"] == 103
    graph = IndicatorGraph()
    values = [graph.read("MEDIAN_BANDS@1", {"period": 3}, c) for c in data]
    assert values[-1]["median"] == 102


def test_klinger_equal_hlc_uses_negative_trend_and_no_hypothetical_force():
    data = [
        replace(c, high=D(high), low=D(low), close=D(close), base_volume=D(10))
        for c, (high, low, close) in zip(
            candles([100] * 3), [(101, 99, 100), (102, 99, 100), (103, 98, 100)]
        )
    ]
    # Bar 1 turns up. Bar 2 has equal H+L+C and therefore turns negative.
    graph = IndicatorGraph()
    values = [graph.read("KLINGER@1", {"fast": 1, "slow": 2, "signal": 1}, c) for c in data]
    assert values[0] == dict(value=D(0), signal=D(0))
    assert values[1]["value"] < 0 and values[2]["value"] > 0


def test_stochastic_rsi_warmup_and_bounds():
    graph = IndicatorGraph()
    data = parse_candles(REFERENCE["candles"], "1h", 1000)
    values = [graph.read("STOCH_RSI@1", {}, c) for c in data]
    assert all(v["k"] is None for v in values[:29])
    assert all(v["d"] is None for v in values[:31])
    assert any(v["d"] is not None for v in values)
    assert all(value is None or 0 <= value <= 100 for v in values for value in v.values())


def test_ergodic_is_ratio_not_true_strength_or_stochastic_momentum():
    data = candles([100, 102, 101, 103, 100, 105])
    graph = IndicatorGraph()
    for c in data:
        true = graph.read("TRUE_STRENGTH@1", {"long_period": 5, "short_period": 20, "signal": 5}, c)
        ergo = graph.read("SMI_ERGODIC@1", {}, c)
        for field in ("value", "signal"):
            if true[field] is None:
                assert ergo[field] is None
            else:
                assert abs(true[field] / 100 - ergo[field]) < D("1e-25")
        if ergo["value"] is not None:
            with localcontext() as ctx:
                ctx.prec = 50
                assert ergo["histogram"] == ergo["value"] - ergo["signal"]


def test_mcginley_zero_and_extreme_magnitude_fail_explicitly():
    sample = candles([100])[0]
    graph = IndicatorGraph()
    graph.read("MCGINLEY@1", {"period": 8}, sample)
    with pytest.raises(AppError, match="zero"):
        graph.read(
            "MCGINLEY@1",
            {"period": 8},
            replace(
                sample,
                open_time_ms=120000,
                close_time_ms=179999,
                open=D(50),
                high=D(50),
                low=D(50),
                close=D(50),
            ),
        )
    graph = IndicatorGraph()
    graph.read(
        "MCGINLEY@1",
        {},
        replace(sample, open=D("1e12"), high=D("1e12"), low=D("1e12"), close=D("1e12")),
    )
    with pytest.raises(AppError, match="magnitude"):
        for i in range(1, 8):
            graph.read(
                "MCGINLEY@1",
                {},
                replace(
                    sample,
                    open_time_ms=(i + 1) * 60000,
                    close_time_ms=(i + 2) * 60000 - 1,
                    open=D("1e-12"),
                    high=D("1e-12"),
                    low=D("1e-12"),
                    close=D("1e-12"),
                ),
            )


def test_relative_vigor_body_and_relative_volatility_direction_are_distinct():
    graph = IndicatorGraph()
    data = [
        replace(c, open=D(100), high=D(102), low=D(100), close=D(101)) for c in candles([101] * 40)
    ]
    observed = [graph.read("RELATIVE_VIGOR@1", {}, c) for c in data]
    assert observed[12]["value"] == D(".5") and observed[15]["signal"] == D(".5")
    assert all(v["value"] is None for v in observed[:12])
    assert all(v["signal"] is None for v in observed[:15])
    for prices, expected in [(range(100, 150), D(100)), (range(150, 100, -1), D(0))]:
        graph = IndicatorGraph()
        values = [graph.read("RELATIVE_VOLATILITY@1", {}, c)["value"] for c in candles(prices)]
        assert values[-1] == expected


@pytest.mark.parametrize(
    "key,parameters",
    [
        ("RCI@1", {"period": 1}),
        ("RCI_RIBBON@1", {"medium": 9}),
        ("KLINGER@1", {"fast": 55}),
        ("STOCH_RSI@1", {"rsi_period": True}),
        ("MCGINLEY@1", {"period": 0}),
        ("MEDIAN_BANDS@1", {"multiplier": "101"}),
        ("MEDIAN_BANDS@1", {"multiplier": "0.0000000000001"}),
        ("STOCHASTIC_MOMENTUM@1", {"smooth": 0}),
    ],
)
def test_invalid_parameters(key, parameters):
    with pytest.raises(AppError):
        resolve_indicator(key, parameters)


@pytest.mark.parametrize("key", sorted(NEW_IDS))
def test_http_worker_snapshot_and_published_fields(client, store, rows, key):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={"indicators": [{"key": "node", "indicator_id": key}]},
    )
    assert response.status_code == 202, response.text
    run = response.json()
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed", done
    assert done["summary"] is None and done["series_metadata"] == run["series_metadata"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators&limit=1000").json()[
        "items"
    ]
    assert len(points) == len(rows)
    assert all(set(p["values"]) == set(done["series_metadata"]) for p in points)


def test_ergodic_histogram_and_two_rvis_use_their_own_scales():
    metadata = analysis_metadata(
        AnalysisRequest(
            indicators=[
                {"key": "erg", "indicator_id": "SMI_ERGODIC@1"},
                {"key": "smi", "indicator_id": "STOCHASTIC_MOMENTUM@1"},
                {"key": "vigor", "indicator_id": "RELATIVE_VIGOR@1"},
                {"key": "vol", "indicator_id": "RELATIVE_VOLATILITY@1"},
                {"key": "median", "indicator_id": "MEDIAN_BANDS@1"},
            ]
        )
    )
    assert metadata["erg__value"]["bounds"] == [-1, 1]
    assert (
        metadata["erg__histogram"]["bounds"] == [-2, 2]
        and metadata["erg__histogram"]["style"] == "histogram"
    )
    assert metadata["erg__histogram"]["pane"] != metadata["erg__value"]["pane"]
    assert metadata["smi__value"]["bounds"] == [-100, 100]
    assert metadata["vigor__value"]["bounds"] == [-1, 1] and metadata["vol__value"]["bounds"] == [
        0,
        100,
    ]
    assert all(
        metadata["median__" + field]["pane"] == "price"
        for field in ("median", "ema", "upper", "lower")
    )


def test_relative_volatility_recovers_after_undefined_deviation_windows():
    graph = IndicatorGraph()
    data = candles([100, 101, 102, 101, 103, 102, 104, 103, 105, 104, 106])
    values = [
        graph.read("RELATIVE_VOLATILITY@1", {"std_period": 5, "smooth": 2}, c)["value"]
        for c in data
    ]
    assert all(v is not None and 0 <= v <= 100 for v in values[-4:])
