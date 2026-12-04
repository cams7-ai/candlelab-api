"""Independent annexes and edge cases for the intrabar indicator expansion."""

import json
import math
from decimal import localcontext
from pathlib import Path
import pytest
from candlelab.domain.candles import parse_candles
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata

REFERENCE = json.loads(
    (Path(__file__).parent / "fixtures/report_intrabar_reference.json").read_text()
)
NEW_IDS = {case["id"] for case in REFERENCE["cases"]}


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: f"{c['id']}-{c['report_id']}")
def test_default_values_and_warmup_match_independent_annex(case):
    graph = IndicatorGraph()
    data = parse_candles(REFERENCE["candles"], "1m", 2000)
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
    data = parse_candles(REFERENCE["candles"], "1m", 2000)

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

    minute_rows = REFERENCE["candles"][:120]
    dataset = upload(client, minute_rows, interval="1m").json()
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
    assert len(points) == len(minute_rows)
    assert all(set(p["values"]) == set(done["series_metadata"]) for p in points)


def minute_data(entries, origin=0):
    from dataclasses import replace
    from decimal import Decimal as D
    from test_tutorial import candles

    sample = candles([100])[0]
    return [
        replace(
            sample,
            open_time_ms=origin + i * 60000,
            close_time_ms=origin + (i + 1) * 60000 - 1,
            open=D(o),
            high=D(max(o, cl) + 1),
            low=D(min(o, cl) - 1),
            close=D(cl),
            base_volume=D(v),
        )
        for i, (o, cl, v) in enumerate(entries)
    ]


def test_different_doji_rules_and_intrabar_path_by_hand():
    data = minute_data(
        [(100, 101, 2), (101, 100, 3), (100, 100, 5), (100, 100, 7), (100, 101, 11)]
        + [(101, 101, 1)] * 5
    )
    graph = IndicatorGraph()
    series = {key: [] for key in NEW_IDS}
    for c in data:
        for key in NEW_IDS:
            series[key].append(graph.read(key, {"aggregate_minutes": 5}, c))
    assert all(
        all(v is None for v in row.values()) for values in series.values() for row in values[:4]
    )
    assert series["UP_DOWN_INTRABAR@1"][4] == dict(up=25, down=-3, bar_open_time_ms=0)
    assert series["VOLUME_DELTA_INTRABAR@1"][4] == dict(
        open=0, high=2, low=-13, close=-2, bar_open_time_ms=0
    )
    assert series["CVD_INTRABAR@1"][4] == dict(
        open=0, high=2, low=-13, close=-2, bar_open_time_ms=0
    )
    assert series["CVD_INTRABAR@1"][9] == dict(
        open=-2, high=3, low=-2, close=3, bar_open_time_ms=300000
    )
    assert series["VOLUME_DELTA_INTRABAR@1"][9] == dict(
        open=0, high=5, low=0, close=5, bar_open_time_ms=300000
    )


def test_partial_first_hour_and_day_are_not_published_as_complete():
    data = parse_candles(REFERENCE["candles"][1:], "1m", 2000)
    graph = IndicatorGraph()
    delta = [graph.read("VOLUME_DELTA_INTRABAR@1", {}, c) for c in data[:119]]
    assert all(all(v is None for v in row.values()) for row in delta[:-1])
    assert delta[-1]["bar_open_time_ms"] == REFERENCE["candles"][60][0]
    graph = IndicatorGraph()
    cvd = [graph.read("CVD_INTRABAR@1", {}, c) for c in data]
    assert all(all(v is None for v in row.values()) for row in cvd[:-1])
    assert cvd[-1]["open"] == 0 and cvd[-1]["bar_open_time_ms"] == REFERENCE["candles"][1440][0]


def test_cvd_resets_at_midnight_and_polarity_carries_across_days():
    data = minute_data([(100, 99, 1)] * 1440 + [(99, 99, 1)] * 5)
    graph = IndicatorGraph()
    values = [graph.read("CVD_INTRABAR@1", {"aggregate_minutes": 5}, c) for c in data]
    assert values[1439]["close"] == -1440
    assert values[1444] == dict(open=0, high=0, low=-5, close=-5, bar_open_time_ms=86400000)


@pytest.mark.parametrize("key", sorted(NEW_IDS))
def test_zero_volume_is_zero_not_missing_and_incomplete_bar_is_missing(key):
    graph = IndicatorGraph()
    values = [
        graph.read(key, {"aggregate_minutes": 5}, c) for c in minute_data([(100, 100, 0)] * 6)
    ]
    assert values[4]["bar_open_time_ms"] == 0
    assert all(value == 0 for value in values[4].values())
    assert all(value is None for value in values[5].values())


@pytest.mark.parametrize("key", sorted(NEW_IDS))
def test_rejects_non_minute_input_and_clock_gaps(key):
    from dataclasses import replace
    from candlelab.domain.errors import AppError

    data = minute_data([(100, 100, 1)] * 3)
    graph = IndicatorGraph()
    with pytest.raises(AppError):
        graph.read(key, {}, replace(data[0], close_time_ms=data[0].open_time_ms + 299999))
    graph = IndicatorGraph()
    graph.read(key, {}, data[0])
    with pytest.raises(AppError):
        graph.read(key, {}, data[2])


@pytest.mark.parametrize("value", [0, 1, 15, True, "60", 60.0])
def test_aggregation_period_is_strict_and_supported(value):
    from candlelab.domain.errors import AppError
    from candlelab.domain.indicators.runtime import resolve_indicator

    with pytest.raises(AppError):
        resolve_indicator("CVD_INTRABAR@1", {"aggregate_minutes": value})


@pytest.mark.parametrize("key", sorted(NEW_IDS))
def test_rejects_incompatible_dataset_before_queuing(client, store, rows, key):
    from conftest import upload, session

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={"indicators": [dict(key="minute", indicator_id=key)]},
    )
    assert response.status_code == 422 and "1m" in response.text
    assert store.db.runs.count_documents({}) == 0


def test_catalog_requirements_are_explicit_without_changing_old_entries():
    from candlelab.domain.indicators.runtime import indicator_catalog

    for item in indicator_catalog():
        if item["id"] in NEW_IDS | {"PRIOR_DAY_VOLUME_PROFILE@1"}:
            assert item["required_interval"] == "1m"
        else:
            assert "required_interval" not in item
    for key in NEW_IDS:
        metadata = analysis_metadata(
            AnalysisRequest(indicators=[dict(key="minute", indicator_id=key)])
        )
        assert metadata["minute__bar_open_time_ms"]["unit"] == "timestamp_ms"
        assert all(
            v["unit"] == "volume" and v["pane"] == "minute"
            for k, v in metadata.items()
            if not k.endswith("bar_open_time_ms")
        )
