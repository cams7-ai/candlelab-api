"""Independent annexes and edge cases for the trend indicator expansion."""

import json
import math
from decimal import localcontext
from pathlib import Path
import pytest
from candlelab.domain.candles import parse_candles
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata

REFERENCE = json.loads((Path(__file__).parent / "fixtures/report_trend_reference.json").read_text())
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


def test_long_history_and_causal_alligator_delay():
    data = parse_candles(REFERENCE["candles"], "1h", 2000)
    graph = IndicatorGraph()
    special = [graph.read("SPECIAL_K@1", {}, c) for c in data]
    assert next(i for i, v in enumerate(special) if v["value"] is not None) == 724
    assert next(i for i, v in enumerate(special) if v["signal"] is not None) == 922
    graph = IndicatorGraph()
    values = [graph.read("WILLIAMS_ALLIGATOR@1", {}, c) for c in data]
    for field, first, period in [("jaw", 20, 13), ("teeth", 12, 8), ("lips", 7, 5)]:
        assert all(v[field] is None for v in values[:first])
        with localcontext() as ctx:
            ctx.prec = 50
            expected = sum((c.high + c.low) / 2 for c in data[:period]) / period
        assert values[first][field] == expected


def test_reference_stops_and_reversal_reset_by_hand():
    from dataclasses import replace
    from decimal import Decimal as D
    from test_tutorial import candles

    data = [
        replace(c, high=D(h), low=D(low))
        for c, (h, low) in zip(
            candles([100, 101, 91, 95, 102]),
            [(101, 99), (102, 100), (101, 90), (96, 90), (103, 95)],
        )
    ]
    graph = IndicatorGraph()
    assert [
        graph.read("VOLATILITY_STOP@1", {"period": 1, "multiplier": "1"}, c)["value"] for c in data
    ] == list(map(D, [98, 99, 102, 97, 94]))
    data = [
        replace(c, high=D(h), low=D(low))
        for c, (h, low) in zip(candles([100, 103, 102]), [(101, 99), (104, 102), (103, 101)])
    ]
    graph = IndicatorGraph()
    parameters = dict(lookback=2, atr_period=2, multiplier="1")
    results = [graph.read("CHANDELIER_EXIT@1", parameters, c) for c in data]
    assert results[0] == dict(long_stop=None, short_stop=None)
    assert results[1] == dict(long_stop=D(101), short_stop=D(102))
    graph = IndicatorGraph()
    results = [graph.read("CHANDE_KROLL@1", {**parameters, "stop_window": 2}, c) for c in data]
    assert results[1] == dict(long_stop=None, short_stop=None)
    assert results[2] == dict(long_stop=D("101.5"), short_stop=D(102))


def test_daily_sessions_exclude_initial_partial_day_and_current_extremes():
    data = parse_candles(REFERENCE["candles"], "1h", 2000)
    graph = IndicatorGraph()
    # Starts one hour into the first day: that day is not a completed reference.
    pivots = [graph.read("PIVOTS_STANDARD@1", {}, c) for c in data[1:73]]
    assert all(v["pivot"] is None for v in pivots[:47])
    assert pivots[47]["pivot"] is not None
    assert all(v == pivots[47] for v in pivots[47:71])
    graph = IndicatorGraph()
    adr = [graph.read("DAILY_ADR@1", {"days": 1}, c)["value"] for c in data[1:73]]
    assert all(v is None for v in adr[:47])
    assert adr[47] == max(c.high for c in data[24:48]) - min(c.low for c in data[24:48])
    assert all(v == adr[47] for v in adr[47:71])
    graph = IndicatorGraph()
    for i, c in enumerate(data[1:49], start=1):
        start = max(1, (i // 24) * 24)
        observed = data[start : i + 1]
        with localcontext() as ctx:
            ctx.prec = 50
            twap = sum((r.open + r.high + r.low + r.close) / 4 for r in observed) / len(observed)
            pivot = (max(r.high for r in observed) + min(r.low for r in observed) + c.close) / 3
        assert graph.read("DAILY_TWAP@1", {}, c)["value"] == twap
        assert graph.read("DEVELOPING_PIVOT@1", {}, c)["value"] == pivot


@pytest.mark.parametrize(
    "key",
    ["DAILY_ADR@1", "PIVOTS_STANDARD@1", "DAILY_TWAP@1", "DEVELOPING_PIVOT@1", "VWAP_PERIODIC@1"],
)
def test_sessions_reject_gaps_and_mixed_duration(key):
    from dataclasses import replace
    from candlelab.domain.errors import AppError

    data = parse_candles(REFERENCE["candles"], "1h", 2000)
    for bad in [data[2], replace(data[1], close_time_ms=data[1].close_time_ms - 1)]:
        graph = IndicatorGraph()
        graph.read(key, {}, data[0])
        with pytest.raises(AppError):
            graph.read(key, {}, bad)


def test_periodic_vwap_uses_dataset_origin_and_volume_not_quote_price():
    from dataclasses import replace
    from decimal import Decimal as D

    data = parse_candles(REFERENCE["candles"], "1h", 2000)[1:80]
    graph = IndicatorGraph()
    for i, c in enumerate(data):
        result = graph.read("VWAP_PERIODIC@1", {"days": 1}, c)["value"]
        if i % 24 == 0:
            with localcontext() as ctx:
                ctx.prec = 50
                assert result == (c.high + c.low + c.close) / 3
    graph = IndicatorGraph()
    assert graph.read("ANCHORED_VWAP@1", {}, replace(data[0], base_volume=D(0)))["value"] is None
    result = graph.read("ANCHORED_VWAP@1", {}, data[1])["value"]
    with localcontext() as ctx:
        ctx.prec = 50
        assert result == (data[1].high + data[1].low + data[1].close) / 3


def test_zero_shift_flat_bands_and_independent_metadata():
    from dataclasses import replace
    from decimal import Decimal as D
    from test_tutorial import candles

    data = [replace(c, high=D(100), low=D(100)) for c in candles([100] * 60)]
    graph = IndicatorGraph()
    for c in data:
        bb = graph.read("BBTREND@1", {}, c)
        cci = graph.read("WOODIES_CCI@1", {}, c)
        stop = graph.read("VOLATILITY_STOP@1", {}, c)
        alligator = graph.read(
            "WILLIAMS_ALLIGATOR@1",
            dict(
                jaw_period=1,
                teeth_period=1,
                lips_period=1,
                jaw_shift=0,
                teeth_shift=0,
                lips_shift=0,
            ),
            c,
        )
        assert alligator == dict(jaw=D(100), teeth=D(100), lips=D(100))
    assert (
        bb == {"value": D(0)} and cci == dict(main=None, turbo=None) and stop == {"value": D(100)}
    )
    for key in NEW_IDS:
        m = analysis_metadata(AnalysisRequest(indicators=[dict(key="node", indicator_id=key)]))
        if key == "BBTREND@1":
            assert m["node__value"]["style"] == "histogram"
        if key in {
            "CHANDE_KROLL@1",
            "CHANDELIER_EXIT@1",
            "WILLIAMS_ALLIGATOR@1",
            "PIVOTS_STANDARD@1",
        }:
            assert all(v["pane"] == "price" and v["unit"] == "price" for v in m.values())


@pytest.mark.parametrize(
    "key,parameters",
    [
        ("WILLIAMS_ALLIGATOR@1", {"jaw_shift": -1}),
        ("WILLIAMS_ALLIGATOR@1", {"lips_shift": True}),
        ("BBTREND@1", {"short": 50}),
        ("WOODIES_CCI@1", {"turbo": 14}),
        ("PMO@1", {"first_period": 1}),
        ("PMO@1", {"second_period": 1}),
        ("DAILY_ADR@1", {"days": 0}),
        ("VWAP_PERIODIC@1", {"days": True}),
        ("CHANDE_KROLL@1", {"stop_window": 0}),
        ("CHANDELIER_EXIT@1", {"multiplier": "101"}),
        ("VOLATILITY_STOP@1", {"multiplier": "0.0000000000001"}),
        ("SPECIAL_K@1", {"signal_period": 0}),
    ],
)
def test_invalid_parameters(key, parameters):
    from candlelab.domain.errors import AppError
    from candlelab.domain.indicators.runtime import resolve_indicator

    with pytest.raises(AppError):
        resolve_indicator(key, parameters)


@pytest.mark.parametrize("step", [60000, 300000, 3600000])
def test_complete_utc_day_is_duration_based_not_fixed_24_bars(step):
    from dataclasses import replace
    from decimal import Decimal as D
    from test_tutorial import candles

    base = candles([100])[0]
    count = 86400000 // step
    graph = IndicatorGraph()
    for i in range(count + 1):
        c = replace(
            base, open_time_ms=i * step, close_time_ms=(i + 1) * step - 1, high=D(101), low=D(99)
        )
        adr = graph.read("DAILY_ADR@1", {"days": 1}, c)["value"]
        pivots = graph.read("PIVOTS_STANDARD@1", {}, c)
        if i < count:
            assert adr is None and pivots["pivot"] is None
        else:
            assert adr == 2 and pivots == dict(pivot=D(100), r1=D(101), s1=D(99))


def test_pmo_custom_filter_uses_alpha_two_over_period():
    from decimal import Decimal as D
    from test_tutorial import candles

    graph = IndicatorGraph()
    values = [
        graph.read("PMO@1", dict(first_period=4, second_period=2, signal=1), c)
        for c in candles([100, 110, 110])
    ]
    assert values == [
        dict(value=None, signal=None),
        dict(value=D(100), signal=D(100)),
        dict(value=D(50), signal=D(50)),
    ]
