"""Frozen independent report references plus edge cases for the new market nodes."""

import json
import math
from pathlib import Path
from dataclasses import replace
from decimal import Decimal as D, localcontext
import pytest
from candlelab.domain.candles import parse_candles
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.runtime import IndicatorGraph, resolve_indicator
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata
from test_tutorial import candles

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/report_market_reference.json").read_text()
)
NEW_IDS = {c["id"] for c in REFERENCE["cases"]} | {"TAKER_VOLUME@1", "CVD@1"}


@pytest.mark.parametrize(
    "case", REFERENCE["cases"], ids=lambda c: f"{c['id']}-report-{c['report_id']}"
)
def test_matches_independent_annex(case):
    data = parse_candles(REFERENCE["candles"], "1h", 1000)
    graph = IndicatorGraph()
    for index, c in enumerate(data):
        values = graph.read(case["id"], {}, c)
        for field, series in case["series"].items():
            expected = series[index]
            actual = values[field]
            if expected is None:
                assert actual is None, (index, field, actual)
            else:
                assert actual is not None, (index, field)
                assert math.isclose(float(actual), expected, rel_tol=1e-9, abs_tol=1e-8), (
                    index,
                    field,
                    actual,
                    expected,
                )


@pytest.mark.parametrize("key", sorted(NEW_IDS))
def test_prefix_causality_isolation_and_metadata(key):
    data = parse_candles(REFERENCE["candles"], "1h", 1000)

    def calculate(rows):
        graph = IndicatorGraph()
        return [graph.read(key, {}, c) for c in rows]

    full = calculate(data)
    assert calculate(data[:71]) == full[:71]
    assert calculate(data) == full
    request = AnalysisRequest(indicators=[dict(key="node", indicator_id=key)])
    assert set(analysis_metadata(request)) == {"node__" + output for output in full[-1]}


def test_taker_fields_are_actual_aggressor_volume_and_not_candle_direction():
    data = candles([100, 102, 101], volume=[10, 10, 10])
    data = [replace(c, taker_base_volume=v) for c, v in zip(data, [D(9), D(1), D(5)])]
    graph = IndicatorGraph()
    assert [graph.read("TAKER_VOLUME@1", {}, c) for c in data] == [
        dict(buy=D(9), sell=D(-1), delta=D(8)),
        dict(buy=D(1), sell=D(-9), delta=D(-8)),
        dict(buy=D(5), sell=D(-5), delta=D(0)),
    ]
    graph = IndicatorGraph()
    assert [graph.read("CVD@1", {}, c)["value"] for c in data] == [D(8), D(0), D(0)]


@pytest.mark.parametrize("key", ["TAKER_VOLUME@1", "CVD@1"])
def test_taker_exceeding_total_is_rejected_only_by_requested_flow_nodes(key):
    c = replace(candles([100])[0], base_volume=D(0), taker_base_volume=D(1))
    graph = IndicatorGraph()
    assert graph.read("VOLUME@1", {}, c)["value"] == 0
    with pytest.raises(AppError):
        graph.read(key, {}, c)


def test_volume24h_uses_quote_volume_and_interval_not_24_bars():
    data = [replace(c, quote_volume=D(7)) for c in candles([100] * 300)]
    graph = IndicatorGraph()
    assert all(graph.read("VOLUME_24H@1", {}, c)["value"] is None for c in data)
    raw = REFERENCE["candles"][:25]
    hourly = parse_candles(raw, "1h", 1000)
    graph = IndicatorGraph()
    values = [graph.read("VOLUME_24H@1", {}, c)["value"] for c in hourly]
    assert values[:23] == [None] * 23
    assert values[23] == sum(c.quote_volume for c in hourly[:24])
    assert values[24] == sum(c.quote_volume for c in hourly[1:25])
    with pytest.raises(AppError):
        graph.read(
            "VOLUME_24H@1",
            {},
            replace(
                hourly[-1],
                open_time_ms=hourly[-1].open_time_ms + 7200000,
                close_time_ms=hourly[-1].close_time_ms + 7200000,
            ),
        )


def test_zero_volume_range_and_equal_closes_have_explicit_null_policies():
    data = [
        replace(c, open=D(100), high=D(100), low=D(100), base_volume=D(0), taker_base_volume=D(0))
        for c in candles([100] * 40)
    ]
    expected = {
        "ADL@1": {"value": D(0)},
        "OBV@1": {"value": D(0)},
        "PVT@1": {"value": D(0)},
        "NET_VOLUME@1": {"value": D(0)},
        "NVI@1": {"value": D(1000)},
        "PVI@1": {"value": D(1000)},
        "CMF@1": {"value": None},
        "MFI@1": {"value": None},
        "CMO@1": {"value": None},
        "BALANCE_OF_POWER@1": {"value": None},
        "WILLIAMS_R@1": {"value": None},
        "BOLLINGER_METRICS@1": {"percent_b": None, "width_pct": D(0)},
        "PVO@1": {"value": None, "signal": None},
        "TAKER_VOLUME@1": {"buy": D(0), "sell": D(0), "delta": D(0)},
    }
    for key, result in expected.items():
        graph = IndicatorGraph()
        for c in data:
            observed = graph.read(key, {}, c)
        assert observed == result, (key, observed)


def test_flat_adl_does_not_poison_following_valid_money_flow():
    data = candles([100, 101])
    data[0] = replace(data[0], high=D(100), low=D(100))
    data[1] = replace(data[1], high=D(101), low=D(99))
    graph = IndicatorGraph()
    assert graph.read("ADL@1", {}, data[0])["value"] == 0
    assert graph.read("ADL@1", {}, data[1])["value"] == data[1].base_volume


def test_aroon_ties_favor_most_recent_extremes():
    graph = IndicatorGraph()
    values = [graph.read("AROON@1", {"period": 2}, c) for c in candles([100] * 3)]
    assert values[:2] == [dict(up=None, down=None, oscillator=None)] * 2
    assert values[-1] == dict(up=D(100), down=D(100), oscillator=D(0))


def test_new_factories_do_not_depend_on_ambient_decimal_precision():
    data = candles(range(100, 130))
    for key in NEW_IDS - {"VOLUME_24H@1"}:
        with localcontext() as context:
            context.prec = 9
            graph = IndicatorGraph()
            low = [graph.read(key, {}, c) for c in data]
        with localcontext() as context:
            context.prec = 70
            graph = IndicatorGraph()
            high = [graph.read(key, {}, c) for c in data]
        assert low == high, key


@pytest.mark.parametrize(
    "key,parameters",
    [
        ("PPO@1", {"fast": 30, "slow": 10}),
        ("ALMA@1", {"sigma": "0"}),
        ("ALMA@1", {"offset": "1.1"}),
        ("ALMA@1", {"offset": "0.0000000000001"}),
        ("ENVELOPE@1", {"percent": "101"}),
        ("BOLLINGER_METRICS@1", {"deviations": "0"}),
        ("CMF@1", {"period": True}),
    ],
)
def test_invalid_parameters(key, parameters):
    with pytest.raises(AppError):
        resolve_indicator(key, parameters)


def test_volume24h_minute_window_requires_1440_bars():
    sample = replace(candles([100])[0], quote_volume=D(7))
    graph = IndicatorGraph()
    values = [
        graph.read(
            "VOLUME_24H@1",
            {},
            replace(sample, open_time_ms=(i + 1) * 60000, close_time_ms=(i + 2) * 60000 - 1),
        )["value"]
        for i in range(1441)
    ]
    assert values[:1439] == [None] * 1439
    assert values[1439:] == [D(10080), D(10080)]


@pytest.mark.parametrize("key", sorted(NEW_IDS))
def test_new_indicator_http_worker_snapshot_and_series(client, store, rows, key):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    request = {"indicators": [{"key": "market", "indicator_id": key}]}
    created = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=request)
    assert created.status_code == 202, created.text
    run = created.json()
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed", done
    assert done["summary"] is None
    assert done["series_metadata"] == run["series_metadata"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators&limit=1000").json()[
        "items"
    ]
    assert len(points) == len(rows)
    assert all(set(point["values"]) == set(done["series_metadata"]) for point in points)


def test_new_units_and_bounds_are_not_inferred_as_price():
    selections = [
        dict(key="mfi", indicator_id="MFI@1"),
        dict(key="cmo", indicator_id="CMO@1"),
        dict(key="williams", indicator_id="WILLIAMS_R@1"),
        dict(key="adl", indicator_id="ADL@1"),
        dict(key="alma", indicator_id="ALMA@1"),
        dict(key="bb", indicator_id="BOLLINGER_METRICS@1"),
        dict(key="aroon", indicator_id="AROON@1"),
        dict(key="financial", indicator_id="VOLUME_24H@1"),
    ]
    metadata = analysis_metadata(AnalysisRequest(indicators=selections))
    assert metadata["mfi__value"]["bounds"] == [0, 100]
    assert metadata["cmo__value"]["bounds"] == [-100, 100]
    assert metadata["williams__value"]["bounds"] == [-100, 0]
    assert metadata["adl__value"]["unit"] == "volume" and metadata["adl__value"]["pane"] != "price"
    assert metadata["alma__value"]["pane"] == "price"
    assert metadata["bb__percent_b"]["pane"] != metadata["bb__width_pct"]["pane"]
    assert metadata["aroon__oscillator"]["bounds"] == [-100, 100]
    assert metadata["financial__value"]["unit"] == "quote_currency"


@pytest.mark.parametrize("key", ["NVI@1", "PVI@1"])
@pytest.mark.parametrize("rising", [True, False])
def test_extreme_volume_index_is_rejected_before_unbounded_serialization(key, rising):
    sample = candles([100])[0]
    data = []
    for i in range(30):
        large = (i % 2 == 1) if rising else (i % 2 == 0)
        price = D("1e12") if large else D(1)
        selected = i % 2 == 1
        volume = D(2 if selected == (key == "PVI@1") else 1)
        data.append(
            replace(
                sample,
                open_time_ms=(i + 1) * 60000,
                close_time_ms=(i + 2) * 60000 - 1,
                open=price,
                high=price,
                low=price,
                close=price,
                base_volume=volume,
            )
        )
    graph = IndicatorGraph()
    with pytest.raises(AppError, match="magnitude"):
        for c in data:
            graph.read(key, {}, c)
