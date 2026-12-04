"""Independent causal reconstruction and manually specified Zigzag pivot cases."""

import gzip
import json
import math
from dataclasses import replace
from decimal import Decimal as D, localcontext
from pathlib import Path
import pytest
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata
from candlelab.domain.candles import parse_candles
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.runtime import IndicatorGraph, resolve_indicator
from test_tutorial import candles

REFERENCE = json.loads(
    gzip.decompress(
        (Path(__file__).parent / "fixtures/report_zigzag_reference.json.gz").read_bytes()
    )
)
ID = "ZIGZAG_CONFIRMED@1"


def ranges(highs, lows):
    return [
        replace(
            c,
            high=D(str(high)),
            low=D(str(low)),
            open=(D(str(high)) + D(str(low))) / 2,
            close=(D(str(high)) + D(str(low))) / 2,
        )
        for c, high, low in zip(candles([100] * len(highs)), highs, lows)
    ]


def test_all_online_fields_match_independent_annex_pivots_and_finalized_anchors():
    graph = IndicatorGraph()
    for i, c in enumerate(parse_candles(REFERENCE["candles"], "1h", 2000)):
        result = graph.read(ID, {}, c)
        for field, expected_values in REFERENCE["series"].items():
            value, expected = result[field], expected_values[i]
            if expected is None:
                assert value is None, (i, field)
            else:
                assert value is not None and math.isclose(
                    float(value), expected, rel_tol=1e-9, abs_tol=1e-8
                ), (i, field)
        for origin in ("pivot_time_ms", "previous_time_ms"):
            if result[origin] is not None:
                assert result[origin] <= c.open_time_ms - 3 * 3600000


def test_stronger_same_side_updates_only_when_confirmed_and_equal_weaker_are_ignored():
    for highs, expected in [
        ([100, 110, 100, 111, 100, 112, 100], [D(110), D(111), D(112)]),
        ([100, 110, 100, 110, 100, 109, 100], [D(110)] * 3),
    ]:
        rows = ranges(highs, [90, 91, 92, 93, 94, 95, 96])
        graph = IndicatorGraph()
        result = [graph.read(ID, {"left": 1, "right": 1}, c) for c in rows]
        assert result[0]["value"] is None and result[1]["value"] is None
        assert [result[i]["value"] for i in (2, 4, 6)] == expected
        assert all(p["previous"] is None for p in result)
        if expected == [D(110)] * 3:
            assert result[4]["high"] is None and result[6]["high"] is None
        assert result[2]["pivot_time_ms"] == rows[1].open_time_ms
        assert result[3]["high"] is None


@pytest.mark.parametrize("low,accepted", [("107.81", False), ("107.8", True), ("107.79", True)])
def test_minimum_reversal_is_inclusive_and_measured_from_latest_endpoint(low, accepted):
    rows = ranges([109, 110, 109, 109, 109], [108, 108.5, 108, low, 108])
    graph = IndicatorGraph()
    result = [graph.read(ID, {"left": 1, "right": 1}, c) for c in rows]
    assert result[2]["value"] == 110
    if accepted:
        assert result[-1]["value"] == D(low) and result[-1]["previous"] == 110
        assert result[-1]["low"] == D(low) and result[-1]["side"] == -1
        assert result[-1]["previous_time_ms"] == rows[1].open_time_ms
    else:
        assert result[-1]["value"] == 110 and result[-1]["low"] is None


def test_simultaneous_high_low_are_processed_high_then_low_and_both_events_survive():
    rows = ranges([105, 110, 105], [95, 90, 95])
    graph = IndicatorGraph()
    for c in rows:
        result = graph.read(ID, {"left": 1, "right": 1}, c)
    assert result == dict(
        value=D(90),
        previous=D(110),
        high=D(110),
        low=D(90),
        side=D(-1),
        pivot_time_ms=D(rows[1].open_time_ms),
        previous_time_ms=D(rows[1].open_time_ms),
    )


def test_flat_ties_and_zero_threshold_conventions():
    rows = ranges([100] * 5, [100] * 5)
    for threshold, side in [("2", 1), ("0", -1)]:
        graph = IndicatorGraph()
        result = [
            graph.read(ID, {"left": 1, "right": 1, "minimum_reversal_pct": threshold}, c)
            for c in rows
        ]
        assert result[-1]["value"] == 100 and result[-1]["side"] == side
        if threshold == "2":
            assert result[-1]["high"] is None and result[-1]["low"] is None
        else:
            assert result[-1]["high"] == result[-1]["low"] == 100


def test_causal_prefix_isolation_and_decimal_context():
    rows = parse_candles(REFERENCE["candles"], "1h", 2000)

    def calculate(items, precision):
        with localcontext() as ctx:
            ctx.prec = precision
            graph = IndicatorGraph()
            return [graph.read(ID, {}, c) for c in items]

    full = calculate(rows, 9)
    assert full == calculate(rows, 70)
    assert calculate(rows[:311], 9) == full[:311]
    changed = rows[:311] + [replace(c, high=c.high + 10000) for c in rows[311:]]
    assert calculate(changed, 9)[:311] == full[:311]
    assert calculate(rows[311:315], 9)[-1]["value"] is None


@pytest.mark.parametrize(
    "params",
    [
        {"left": 0},
        {"right": True},
        {"minimum_reversal_pct": "-1"},
        {"minimum_reversal_pct": "100.01"},
        {"minimum_reversal_pct": "NaN"},
        {"minimum_reversal_pct": 2},
    ],
)
def test_invalid_parameters(params):
    with pytest.raises(AppError):
        resolve_indicator(ID, params)


def test_metadata_units_origins_and_selected_output():
    req = AnalysisRequest(indicators=[dict(key="zig", indicator_id=ID)])
    meta = analysis_metadata(req)
    assert meta["zig__value"]["unit"] == "price" and meta["zig__value"]["pane"] == "price"
    assert meta["zig__side"]["unit"] == "state" and meta["zig__side"]["bounds"] == [-1, 1]
    assert meta["zig__pivot_time_ms"]["unit"] == "timestamp_ms"
    restricted = AnalysisRequest(
        indicators=[dict(key="zig", indicator_id=ID, outputs=["high", "low"])]
    )
    assert set(analysis_metadata(restricted)) == {"zig__high", "zig__low"}


def test_http_worker_snapshot_no_orders_and_selected_fields(client, store, rows):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={
            "indicators": [
                dict(
                    key="zig",
                    indicator_id=ID,
                    parameters={"left": 1, "right": 1, "minimum_reversal_pct": "0.5"},
                    outputs=["value", "side", "pivot_time_ms"],
                )
            ]
        },
    )
    assert response.status_code == 202, response.text
    run = response.json()
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed" and done["summary"] is None
    assert (
        done["series_metadata"] == run["series_metadata"]
        and done["parameters"] == run["parameters"]
    )
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators").json()["items"]
    assert len(points) == len(rows) and all(
        set(p["values"]) == set(done["series_metadata"]) for p in points
    )
    assert (
        store.db.series.count_documents(
            dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
        )
        == 0
    )
