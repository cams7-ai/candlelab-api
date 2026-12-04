"""Independent annexes and edge cases for the confirmation indicator expansion."""

import json
import math
from decimal import localcontext
from pathlib import Path
import pytest
from candlelab.domain.candles import parse_candles
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/report_confirmation_reference.json").read_text()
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


class Scripted:
    def __init__(self, values, mapping=False):
        self.values, self.mapping = iter(values), mapping

    def update(self, _):
        value = next(self.values)
        return {"value": value} if self.mapping else value


def detection_rows(highs, lows=None):
    from decimal import Decimal as D
    from dataclasses import replace
    from test_tutorial import candles

    lows = lows or [99] * len(highs)
    return [
        replace(c, high=D(h), low=D(low))
        for c, h, low in zip(candles([100] * len(highs)), highs, lows)
    ]


def test_divergence_only_on_confirmation_and_distance_limits():
    from candlelab.domain.indicators.confirmation_components import (
        Divergence,
        RSIDivergenceParameters,
    )

    data = detection_rows([101, 105, 101, 102, 106, 101])
    for minimum, maximum, expected in [(3, 3, -1), (4, 6, 0), (1, 2, 0)]:
        node = Divergence(
            RSIDivergenceParameters(left=1, right=1, min_distance=minimum, max_distance=maximum)
        )
        node.oscillator = Scripted([50, 80, 50, 50, 70, 50])
        values = [node.update(c) for c in data]
        assert all(v["bearish"] == 0 for v in values[:-1])
        assert values[-1]["bearish"] == expected
        assert values[-1]["pivot_time_ms"] == (data[4].open_time_ms if expected else None)


def test_knoxville_filter_ignores_confirmation_bars_and_includes_pivot_endpoints():
    from candlelab.domain.indicators.confirmation_components import Divergence, KnoxvilleParameters

    data = detection_rows([101, 105, 101, 102, 106, 101])
    for filters, expected in [
        ([50, 50, 50, 50, 50, 99], 0),
        ([50, 70, 50, 50, 50, 50], -1),
        ([50, 50, 50, 50, 70, 50], -1),
    ]:
        node = Divergence(
            KnoxvilleParameters(left=1, right=1, min_distance=3, max_distance=3), True
        )
        node.oscillator = Scripted([0, 20, 0, 0, 10, 0], True)
        node.filter = Scripted(filters)
        values = [node.update(c) for c in data]
        assert values[-1]["bearish"] == expected


def test_simultaneous_divergences_are_preserved_and_consecutive_pivots_replace_old():
    from candlelab.domain.indicators.confirmation_components import (
        Divergence,
        RSIDivergenceParameters,
    )

    data = detection_rows([101, 105, 101, 102, 102, 107, 101], [99, 99, 95, 99, 99, 90, 99])
    node = Divergence(RSIDivergenceParameters(left=1, right=1, min_distance=1, max_distance=6))
    node.oscillator = Scripted([50, 80, 20, 80, 50, 50, 50])
    values = [node.update(c) for c in data]
    assert values[-1]["bullish"] == 1 and values[-1]["bearish"] == -1
    assert values[-1]["pivot_time_ms"] == data[5].open_time_ms
    data = detection_rows([101, 105, 101, 106, 101, 107, 101])
    node = Divergence(RSIDivergenceParameters(left=1, right=1, min_distance=4, max_distance=6))
    node.oscillator = Scripted([50, 80, 50, 70, 50, 60, 50])
    assert all(node.update(c)["bearish"] == 0 for c in data)


def test_reversal_uses_macd_zero_not_signal_cross_and_strict_k_thresholds():
    from candlelab.domain.indicators.confirmation_components import Reversal, ReversalParameters

    class MACD:
        def __init__(self):
            self.values = iter([0, 1, 0, -1, 0, 1, 0, -1])

        def update(self, _):
            return {"macd": next(self.values), "signal": 999}

    class Stoch:
        def update(self, _):
            return {"k": next(self.values)}

        def __init__(self):
            self.values = iter([10, 10, 20, 90, 80, 20, 80, 80])

    node = Reversal(ReversalParameters())
    node.macd, node.stoch = MACD(), Stoch()
    from test_tutorial import candles

    assert [node.update(c)["condition"] for c in candles([100] * 8)] == [0, 1, 0, -1, 0, 0, 0, 0]


@pytest.mark.parametrize("rising", [True, False])
def test_reversal_actual_kernels_can_publish_both_directions(rising):
    from candlelab.domain.indicators.confirmation_components import Reversal, ReversalParameters
    from test_tutorial import candles

    prices = [100, 99, 98, 97, 98, 99, 100] if rising else [100, 101, 102, 103, 102, 101, 100]
    # Broad thresholds deliberately make the conjunction reachable in a hand case.
    node = Reversal(
        ReversalParameters(
            fast=1,
            slow=2,
            stoch_period=2,
            smooth_k=1,
            oversold="90" if rising else "0",
            overbought="100" if rising else "10",
        )
    )
    values = [node.update(c) for c in candles(prices)]
    assert any(v["condition"] == (1 if rising else -1) for v in values)


def block_rows(count=36, step=300000, origin=0):
    from dataclasses import replace
    from decimal import Decimal as D
    from test_tutorial import candles

    sample = candles([100])[0]
    return [
        replace(
            sample,
            open_time_ms=origin + i * step,
            close_time_ms=origin + (i + 1) * step - 1,
            open=D(100 if i < 12 else 105),
            close=D(100 if i < 12 else 105),
            high=D(101 if i < 12 else 106),
            low=D(99 if i < 12 else 104),
        )
        for i in range(count)
    ]


def test_missed_pivot_closes_full_observation_block_and_counts_last_bar_touch():
    from dataclasses import replace
    from decimal import Decimal as D

    data = block_rows()
    graph = IndicatorGraph()
    values = [graph.read("MISSED_PIVOT@1", {"hours": 1}, c) for c in data]
    assert all(v["pivot"] is None for v in values[:12])
    assert all(v["pivot"] == 100 for v in values[12:24])
    assert all(v["missed_pivot"] is None for v in values[:23])
    assert values[23]["missed_pivot"] == 100
    assert values[24]["pivot"] == 105 and values[24]["missed_pivot"] is None
    # Inclusive touch at the lower bound of the last candle cancels the marker.
    data[23] = replace(data[23], low=D(100))
    graph = IndicatorGraph()
    values = [graph.read("MISSED_PIVOT@1", {"hours": 1}, c) for c in data]
    assert values[23]["missed_pivot"] is None


def test_block_pivot_excludes_first_partial_and_is_available_in_next_partial_block():
    graph = IndicatorGraph()
    data = block_rows()[1:25]
    values = [graph.read("UTC_BLOCK_PIVOT@1", {"hours": 1}, c)["value"] for c in data]
    assert all(v is None for v in values[:23])
    assert values[23] == 105


@pytest.mark.parametrize("step", [60000, 300000, 3600000])
def test_block_duration_is_hours_not_candle_count(step):
    graph = IndicatorGraph()
    count = 8 * 3600000 // step
    for i, c in enumerate(block_rows(count + 1, step)):
        v = graph.read("UTC_BLOCK_PIVOT@1", {}, c)["value"]
        if i < count:
            assert v is None
        else:
            assert v is not None


@pytest.mark.parametrize("key", ["UTC_BLOCK_PIVOT@1", "MISSED_PIVOT@1"])
def test_block_pivots_reject_clock_gaps(key):
    from candlelab.domain.errors import AppError

    data = block_rows()
    graph = IndicatorGraph()
    graph.read(key, {}, data[0])
    with pytest.raises(AppError):
        graph.read(key, {}, data[2])


@pytest.mark.parametrize(
    "key,parameters",
    [
        ("RSI_DIVERGENCE@1", {"min_distance": 61}),
        ("RSI_DIVERGENCE@1", {"right": True}),
        ("KNOXVILLE_DIVERGENCE@1", {"oversold": "70"}),
        ("KNOXVILLE_DIVERGENCE@1", {"momentum_period": 0}),
        ("ROB_BOOKER_REVERSAL@1", {"fast": 26}),
        ("ROB_BOOKER_REVERSAL@1", {"overbought": "101"}),
        ("ROB_BOOKER_REVERSAL@1", {"oversold": "0.0000000000001"}),
        ("ROB_BOOKER_REVERSAL@1", {"smooth_k": True}),
        ("UTC_BLOCK_PIVOT@1", {"hours": 5}),
        ("MISSED_PIVOT@1", {"hours": 0}),
        ("MISSED_PIVOT@1", {"hours": 25}),
    ],
)
def test_invalid_confirmation_parameters(key, parameters):
    from candlelab.domain.errors import AppError
    from candlelab.domain.indicators.runtime import resolve_indicator

    with pytest.raises(AppError):
        resolve_indicator(key, parameters)


def test_confirmation_metadata_keeps_price_states_rsi_and_origin_separate():
    for key in NEW_IDS:
        m = analysis_metadata(AnalysisRequest(indicators=[dict(key="confirm", indicator_id=key)]))
        for field, value in m.items():
            name = field.split("__")[1]
            if name == "pivot_time_ms":
                assert value["unit"] == "timestamp_ms"
            elif name in {"bullish", "bearish", "condition"}:
                assert value["bounds"] == [-1, 1] and value["style"] == "histogram"
            elif (
                name in {"stoch_k", "filter_rsi"}
                or name == "oscillator"
                and key == "RSI_DIVERGENCE@1"
            ):
                assert value["bounds"] == [0, 100]
            elif key in {"MISSED_PIVOT@1", "UTC_BLOCK_PIVOT@1"}:
                assert value["pane"] == "price" and value["unit"] == "price"
