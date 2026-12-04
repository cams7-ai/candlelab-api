"""Independent annexes and edge cases for the context indicator expansion."""

import json
import math
from decimal import localcontext
from pathlib import Path
import pytest
from candlelab.domain.candles import parse_candles
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/report_context_reference.json").read_text()
)
NEW_IDS = {case["id"] for case in REFERENCE["cases"]}


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: f"{c['id']}-{c['report_id']}")
def test_default_values_and_warmup_match_independent_annex(case):
    graph = IndicatorGraph()
    data = parse_candles(REFERENCE["candles"], "1h", 2000)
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
    data = parse_candles(REFERENCE["candles"], "1h", 2000)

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


def test_regression_final_endpoint_matches_retrospective_annex_without_backfill():
    case = next(c for c in REFERENCE["cases"] if c["id"] == "ROLLING_REGRESSION_CHANNEL@1")
    graph = IndicatorGraph()
    rows = parse_candles(case["tail_candles"], "1h", 2000)
    values = [graph.read(case["id"], {}, c) for c in rows]
    assert all(all(v is None for v in row.values()) for row in values[:-1])
    for field, expected in case["tail_expected"].items():
        assert math.isclose(float(values[-1][field]), expected, rel_tol=1e-9, abs_tol=1e-8)


def test_regression_by_hand_line_flat_and_residual_population_deviation():
    from decimal import Decimal as D
    from test_tutorial import candles

    for prices, expected in [
        ([100, 101, 102], dict(mean=D(102), upper=D(102), lower=D(102))),
        ([100] * 3, dict(mean=D(100), upper=D(100), lower=D(100))),
    ]:
        graph = IndicatorGraph()
        for c in candles(prices):
            value = graph.read("ROLLING_REGRESSION_CHANNEL@1", {"period": 3}, c)
        assert value == expected
    graph = IndicatorGraph()
    for c in candles([100, 103, 100]):
        value = graph.read("ROLLING_REGRESSION_CHANNEL@1", {"period": 3}, c)
    with localcontext() as ctx:
        ctx.prec = 50
        assert value == dict(
            mean=D(101), upper=D(101) + 2 * D(2).sqrt(), lower=D(101) - 2 * D(2).sqrt()
        )


def test_sma_cross_equality_is_not_a_trade_and_does_not_cross_at_first_seed():
    from decimal import Decimal as D
    from test_tutorial import candles

    graph = IndicatorGraph()
    values = [
        graph.read("MA_CROSS@1", dict(fast=1, slow=2), c)
        for c in candles([100, 100, 101, 101, 100, 100, 101])
    ]
    assert [v["crossing"] for v in values] == [None, D(0), D(1), D(0), D(-1), D(0), D(1)]
    graph = IndicatorGraph()
    values = [graph.read("MA_CROSS@1", dict(fast=1, slow=2), c) for c in candles([100, 101])]
    assert values[-1]["crossing"] == 0


def test_fractals_preserve_ties_and_confirmation_origin():
    from test_tutorial import candles

    graph = IndicatorGraph()
    values = [graph.read("WILLIAMS_FRACTAL@1", {"wing": 2}, c) for c in candles([100] * 6)]
    assert all(v == dict(high=None, low=None, pivot_time_ms=None) for v in values[:4])
    assert values[4]["pivot_time_ms"] == candles([100] * 6)[2].open_time_ms
    assert values[4]["high"] is not None and values[4]["low"] is not None
    assert values[5]["pivot_time_ms"] == candles([100] * 6)[3].open_time_ms


def timed_candle(index, step=3600000, volume=1, origin=0):
    from dataclasses import replace
    from decimal import Decimal as D
    from test_tutorial import candles

    return replace(
        candles([100])[0],
        open_time_ms=origin + index * step,
        close_time_ms=origin + (index + 1) * step - 1,
        base_volume=D(volume),
    )


@pytest.mark.parametrize("step", [60000, 300000, 3600000])
def test_relative_volume_uses_previous_same_offset_and_both_modes(step):
    from decimal import Decimal as D

    count = 86400000 // step
    graph = IndicatorGraph()
    for i in range(count * 3):
        day, slot = divmod(i, count)
        c = timed_candle(i, step, volume=(slot + 1) * (day + 1))
        for mode in ["regular", "cumulative"]:
            value = graph.read("RELATIVE_VOLUME_TIME@1", dict(days=5, mode=mode), c)["value"]
            if day == 0:
                assert value is None
            else:
                assert value == D(2)  # day1:2/1; day2:3/mean(1,2)


def test_relative_volume_cumulative_discards_partial_prefix_regular_keeps_slot():
    graph = IndicatorGraph()
    for i in range(49):
        c = timed_candle(i, origin=3600000, volume=2)
        regular = graph.read("RELATIVE_VOLUME_TIME@1", {}, c)["value"]
        cumulative = graph.read("RELATIVE_VOLUME_TIME@1", {"mode": "cumulative"}, c)["value"]
        if i == 24:
            assert regular == 1 and cumulative is None
        if i == 47:
            assert cumulative == 1  # third UTC day: full day2 prefix is available


def test_relative_volume_history_window_excludes_current_day_and_zero_denominator():
    graph = IndicatorGraph()
    for i in range(96):
        day = i // 24
        c = timed_candle(i, volume=[0, 2, 4, 12][day])
        value = graph.read("RELATIVE_VOLUME_TIME@1", {"days": 2}, c)["value"]
        if day < 2:
            assert value is None
        elif day == 2:
            assert value == 4  # mean(0,2)=1
        else:
            assert value == 4  # mean(2,4)=3, dropping day0


def test_sessions_support_overlap_overnight_and_exclusive_end():
    graph = IndicatorGraph()
    values = [graph.read("UTC_SESSIONS@1", {}, timed_candle(i)) for i in range(24)]
    assert [i for i, v in enumerate(values) if v["active_a"]] == list(range(7, 15))
    assert [i for i, v in enumerate(values) if v["active_b"]] == list(range(13, 21))
    assert values[13] == dict(active_a=1, active_b=1)
    graph = IndicatorGraph()
    parameters = dict(start_a=22, end_a=2, start_b=0, end_b=24)
    values = [graph.read("UTC_SESSIONS@1", parameters, timed_candle(i)) for i in range(48)]
    assert [i for i, v in enumerate(values[:24]) if v["active_a"]] == [0, 1, 22, 23]
    assert all(v["active_b"] == 1 for v in values)
    # A five-minute candle at the end boundary is outside; classification is by open.
    graph = IndicatorGraph()
    assert (
        graph.read("UTC_SESSIONS@1", {}, timed_candle(0, 300000, origin=15 * 3600000))["active_a"]
        == 0
    )


@pytest.mark.parametrize("key", ["RELATIVE_VOLUME_TIME@1", "UTC_SESSIONS@1"])
def test_context_clocks_reject_gaps(key):
    from candlelab.domain.errors import AppError

    graph = IndicatorGraph()
    graph.read(key, {}, timed_candle(0))
    with pytest.raises(AppError):
        graph.read(key, {}, timed_candle(2))


@pytest.mark.parametrize(
    "key,parameters",
    [
        ("MA_CROSS@1", dict(fast=21)),
        ("MA_CROSS@1", dict(fast=True)),
        ("MA_RIBBON@1", dict(longest=20)),
        ("ROLLING_REGRESSION_CHANNEL@1", dict(period=1)),
        ("ROLLING_REGRESSION_CHANNEL@1", dict(multiplier="101")),
        ("ROLLING_REGRESSION_CHANNEL@1", dict(multiplier="0.0000000000001")),
        ("WILLIAMS_FRACTAL@1", dict(wing=0)),
        ("RELATIVE_VOLUME_TIME@1", dict(days=0)),
        ("RELATIVE_VOLUME_TIME@1", dict(mode="future")),
        ("UTC_SESSIONS@1", dict(start_a=15)),
        ("UTC_SESSIONS@1", dict(end_b=25)),
        ("UTC_SESSIONS@1", dict(start_b=True)),
    ],
)
def test_invalid_context_parameters(key, parameters):
    from candlelab.domain.indicators.runtime import resolve_indicator
    from candlelab.domain.errors import AppError

    with pytest.raises(AppError):
        resolve_indicator(key, parameters)


def test_context_metadata_separates_states_ratio_price_and_origin_timestamp():
    for key in NEW_IDS:
        m = analysis_metadata(AnalysisRequest(indicators=[dict(key="ctx", indicator_id=key)]))
        if key == "MA_CROSS@1":
            assert m["ctx__crossing"]["bounds"] == [-1, 1] and m["ctx__crossing"]["pane"] != "price"
            assert m["ctx__fast"]["pane"] == "price" and m["ctx__slow"]["pane"] == "price"
        elif key == "UTC_SESSIONS@1":
            assert all(v["bounds"] == [0, 1] and v["unit"] == "state" for v in m.values())
        elif key == "RELATIVE_VOLUME_TIME@1":
            assert m["ctx__value"]["unit"] == "ratio"
        elif key == "WILLIAMS_FRACTAL@1":
            assert m["ctx__pivot_time_ms"]["unit"] == "timestamp_ms"
        else:
            assert all(v["pane"] == "price" and v["unit"] == "price" for v in m.values())
