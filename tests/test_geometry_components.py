"""Independent annexes and edge cases for the geometry indicator expansion."""

import json
import math
from decimal import localcontext
from pathlib import Path
import pytest
from candlelab.domain.candles import parse_candles
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/report_geometry_reference.json").read_text()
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


@pytest.mark.parametrize(
    "case", [c for c in REFERENCE["cases"] if "tail_expected" in c], ids=lambda c: c["id"]
)
def test_final_endpoint_matches_retrospective_annex_after_local_warmup(case):
    graph = IndicatorGraph()
    for c in parse_candles(REFERENCE["tail_candles"], "1h", 1000):
        values = graph.read(case["id"], {}, c)
    for field, expected in case["tail_expected"].items():
        assert values[field] is not None and math.isclose(
            float(values[field]), expected, rel_tol=1e-9, abs_tol=1e-8
        )


def test_real_gap_event_outside_prefix_matches_annex():
    case = next(c for c in REFERENCE["cases"] if c["id"] == "RANGE_GAPS@1")
    graph = IndicatorGraph()
    for c in parse_candles(case["event_candles"], "1h", 1000):
        values = graph.read(case["id"], {}, c)
    for field, expected in case["event_expected"].items():
        assert math.isclose(float(values[field]), expected, rel_tol=1e-9, abs_tol=1e-8)


def pivot_rows(highs, lows):
    from dataclasses import replace
    from decimal import Decimal as D
    from test_tutorial import candles

    return [
        replace(c, high=D(h), low=D(low))
        for c, h, low in zip(candles([100] * len(highs)), highs, lows)
    ]


def test_fibonacci_and_pitchfork_by_hand_wait_for_third_confirmed_anchor():
    data = pivot_rows([105, 106, 108, 120, 110, 109, 111], [99, 90, 98, 99, 97, 95, 99])
    graph = IndicatorGraph()
    results = {}
    for key in [
        "PIVOT_FIB_EXTENSION@1",
        "PIVOT_FIB_RETRACEMENT@1",
        "PIVOT_PITCHFORK@1",
        "PIVOT_TRENDLINE@1",
    ]:
        graph = IndicatorGraph()
        values = [graph.read(key, dict(left=1, right=1), c) for c in data]
        assert all(all(v is None for v in point.values()) for point in values[:-1])
        results[key] = values[-1]
    from decimal import Decimal as D

    extension = results["PIVOT_FIB_EXTENSION@1"]
    assert [extension[k] for k in ["r_1000", "r_1272", "r_1618"]] == [
        D(125),
        D("133.16"),
        D("143.54"),
    ]
    retracement = results["PIVOT_FIB_RETRACEMENT@1"]
    assert [retracement[k] for k in ["r_0382", "r_0500", "r_0618"]] == [
        D("104.55"),
        D("107.5"),
        D("110.45"),
    ]
    fork = results["PIVOT_PITCHFORK@1"]
    for field, expected in [
        ("median", 119.16666666666667),
        ("parallel_b", 137.5),
        ("parallel_c", 100.83333333333333),
    ]:
        assert math.isclose(float(fork[field]), expected, abs_tol=1e-9)
    assert (
        extension["a_time_ms"] == data[1].open_time_ms
        and extension["b_time_ms"] == data[3].open_time_ms
        and extension["c_time_ms"] == data[5].open_time_ms
    )
    trendline = results["PIVOT_TRENDLINE@1"]
    assert trendline == dict(
        value=D("96.25"), first_time_ms=data[1].open_time_ms, second_time_ms=data[5].open_time_ms
    )


@pytest.mark.parametrize("side", ["high", "low"])
def test_same_side_replaces_only_stronger_but_raw_extremes_keep_equal_pivots(side):
    from candlelab.domain.indicators.geometry_components import ConfirmedAnchors, AnchorParameters

    if side == "high":
        data = pivot_rows([105, 110, 107, 115, 108, 115, 109], [95, 94, 93, 92, 91, 90, 89])
    else:
        data = pivot_rows([105, 106, 107, 108, 109, 110, 111], [95, 90, 94, 85, 93, 85, 94])
    node = ConfirmedAnchors(AnchorParameters(left=1, right=1))
    for c in data:
        node.update(c)
    assert len(node.alternating) == 1 and node.alternating[-1].index == 3
    assert [a.index for a in node.extremes[side]] == [3, 5]
    graph = IndicatorGraph()
    values = [graph.read("PIVOT_TRENDLINE@1", dict(left=1, right=1, side=side), c) for c in data]
    assert values[-1]["value"] == (115 if side == "high" else 85)
    assert (
        values[-1]["first_time_ms"] == data[3].open_time_ms
        and values[-1]["second_time_ms"] == data[5].open_time_ms
    )


def test_geometry_remains_causal_when_new_anchor_replaces_the_selected_triple():
    data = parse_candles(REFERENCE["candles"], "1h", 2000)
    for key in ["PIVOT_FIB_EXTENSION@1", "PIVOT_FIB_RETRACEMENT@1", "PIVOT_PITCHFORK@1"]:
        full = IndicatorGraph()
        values = [full.read(key, {}, c) for c in data]
        assert len({str(v) for v in values if any(x is not None for x in v.values())}) > 5
        for cutoff in [31, 117, 599]:
            prefix = IndicatorGraph()
            assert [prefix.read(key, {}, c) for c in data[:cutoff]] == values[:cutoff]


def test_tied_dual_extremes_do_not_divide_by_zero_or_require_future_bars():
    from test_tutorial import candles

    data = candles([100] * 20)
    for key in [
        "PIVOT_FIB_EXTENSION@1",
        "PIVOT_FIB_RETRACEMENT@1",
        "PIVOT_PITCHFORK@1",
        "PIVOT_TRENDLINE@1",
    ]:
        graph = IndicatorGraph()
        values = [graph.read(key, dict(left=1, right=1), c) for c in data]
        assert all(v is None or v.is_finite() for point in values for v in point.values())
        assert any(v is not None for v in values[-1].values())


def test_chop_zone_manual_slope_strict_threshold_and_zero_atr():
    from dataclasses import replace
    from decimal import Decimal as D
    from test_tutorial import candles

    graph = IndicatorGraph()
    values = [
        graph.read("CHOP_ZONE@1", dict(ema_period=1, atr_period=1, threshold="0.5"), c)
        for c in candles([100, 101, 100, 100])
    ]
    assert values[0] == dict(value=None, zone=None)
    assert values[1] == dict(value=D(".5"), zone=D(0))
    assert values[2] == dict(value=D("-.5"), zone=D(0))
    assert values[3] == dict(value=D(0), zone=D(0))
    graph = IndicatorGraph()
    for c in candles([100] * 4):
        assert graph.read(
            "CHOP_ZONE@1", dict(ema_period=1, atr_period=1), replace(c, high=c.close, low=c.close)
        ) == dict(value=None, zone=None)


def test_range_gaps_are_strict_detect_only_and_reject_missing_data():
    from test_tutorial import candles
    from candlelab.domain.errors import AppError

    graph = IndicatorGraph()
    values = [graph.read("RANGE_GAPS@1", {}, c) for c in candles([100, 105, 100, 102])]
    assert values == [
        dict(lower=None, upper=None, direction=None),
        dict(lower=101, upper=104, direction=1),
        dict(lower=101, upper=104, direction=-1),
        dict(lower=None, upper=None, direction=0),
    ]
    graph = IndicatorGraph()
    data = candles([100, 105, 110])
    graph.read("RANGE_GAPS@1", {}, data[0])
    with pytest.raises(AppError):
        graph.read("RANGE_GAPS@1", {}, data[2])


@pytest.mark.parametrize(
    "key,parameters",
    [
        ("PIVOT_FIB_EXTENSION@1", {"left": 0}),
        ("PIVOT_FIB_RETRACEMENT@1", {"right": True}),
        ("PIVOT_PITCHFORK@1", {"left": 1.5}),
        ("PIVOT_TRENDLINE@1", {"side": "both"}),
        ("CHOP_ZONE@1", {"threshold": "101"}),
        ("CHOP_ZONE@1", {"threshold": "0.0000000000001"}),
        ("CHOP_ZONE@1", {"threshold": 0.1}),
        ("CHOP_ZONE@1", {"ema_period": False}),
        ("RANGE_GAPS@1", {"lookback": 5}),
    ],
)
def test_invalid_geometry_parameters(key, parameters):
    from candlelab.domain.errors import AppError
    from candlelab.domain.indicators.runtime import resolve_indicator

    with pytest.raises(AppError):
        resolve_indicator(key, parameters)


def test_geometry_metadata_separates_timestamps_states_ratio_and_price():
    for key in NEW_IDS:
        metadata = analysis_metadata(
            AnalysisRequest(indicators=[dict(key="shape", indicator_id=key)])
        )
        for field, m in metadata.items():
            if field.endswith("_time_ms"):
                assert m["unit"] == "timestamp_ms"
            elif field.endswith(("__zone", "__direction")):
                assert m["bounds"] == [-1, 1] and m["style"] == "histogram"
            elif key == "CHOP_ZONE@1":
                assert m["unit"] == "ratio"
            else:
                assert m["unit"] == "price" and m["pane"] == "price"
