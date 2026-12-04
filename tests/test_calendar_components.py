"""Independent monthly annex samples and causal calendar edge cases."""

import gzip
import json
import math
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D, localcontext
from pathlib import Path
import pytest
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata, simulate_analysis
from candlelab.domain.candles import parse_candles
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.runtime import IndicatorGraph, resolve_indicator
from test_tutorial import candles

REFERENCE = json.loads(
    gzip.decompress(
        (Path(__file__).parent / "fixtures/report_calendar_reference.json.gz").read_bytes()
    )
)
ID = "SEASONALITY_MONTH@1"
DAY = 86400000


def daily(start, end):
    first = int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp()) * 1000
    last = int(datetime.fromisoformat(end).replace(tzinfo=timezone.utc).timestamp()) * 1000
    base = candles([100])[0]
    return [
        replace(
            base,
            open_time_ms=t,
            close_time_ms=t + DAY - 1,
            open=D(100),
            close=D(110) if datetime.fromtimestamp(t / 1000, timezone.utc).year == 2023 else D(90),
        )
        for t in range(first, last, DAY)
    ]


@pytest.mark.parametrize("case", REFERENCE["cases"], ids=lambda c: str(c["month"]))
def test_real_annex_monthly_returns_and_statistics(case):
    graph = IndicatorGraph()
    data = parse_candles(REFERENCE["candles"], "1h", 20000)
    changes = []
    previous = D(0)
    for i, c in enumerate(data):
        result = graph.read(ID, {"month": case["month"]}, c)
        if result["sample_count"] != previous:
            changes.append((i, result))
            previous = result["sample_count"]
    assert len(changes) == 2
    for (_, point), expected in zip(changes, case["samples"]):
        assert math.isclose(
            float(point["last_return_pct"]), expected["return_pct"], rel_tol=1e-9, abs_tol=1e-8
        )
    assert math.isclose(
        float(result["mean_return_pct"]), case["mean_return_pct"], rel_tol=1e-9, abs_tol=1e-8
    )
    assert math.isclose(
        float(result["stddev_sample_pct"]), case["stddev_sample_pct"], rel_tol=1e-9, abs_tol=1e-8
    )
    first_index, first = changes[0]
    assert first["stddev_sample_pct"] is None and first["sample_count"] == 1
    assert graph.read(ID, {"month": case["month"]}, data[-1]) == result
    prefix = IndicatorGraph()
    before = [prefix.read(ID, {"month": case["month"]}, c) for c in data[:first_index]]
    assert all(p["mean_return_pct"] is None and p["sample_count"] == 0 for p in before)


def test_by_hand_sample_deviation_final_close_and_no_backfill():
    data = daily("2023-01-01", "2024-02-01")
    graph = IndicatorGraph()
    results = [graph.read(ID, {}, c) for c in data]
    assert results[29]["mean_return_pct"] is None
    assert results[30]["mean_return_pct"] == 10
    assert results[-2]["sample_count"] == 1
    assert results[-1]["sample_count"] == 2 and results[-1]["mean_return_pct"] == 0
    with localcontext() as ctx:
        ctx.prec = 50
        assert results[-1]["stddev_sample_pct"] == D(200).sqrt()
    changed = list(data)
    changed[-1] = replace(changed[-1], close=D(120))
    other = IndicatorGraph()
    assert [other.read(ID, {}, c) for c in changed][:-1] == results[:-1]


@pytest.mark.parametrize(
    "start,end,removed,count",
    [
        ("2023-01-02", "2023-02-01", None, 0),
        ("2023-01-01", "2023-01-31", None, 0),
        ("2023-01-01", "2023-02-01", 12, 0),
        ("2024-02-01", "2024-03-01", None, 1),
        ("2024-02-02", "2024-03-01", None, 0),
    ],
)
def test_partial_months_gaps_and_leap_year(start, end, removed, count):
    data = daily(start, end)
    if removed is not None:
        del data[removed]
    graph = IndicatorGraph()
    month = 2 if "-02-" in start else 1
    for c in data:
        result = graph.read(ID, {"month": month}, c)
    assert result["sample_count"] == count
    if not count:
        assert result["mean_return_pct"] is None


@pytest.mark.parametrize("value", [0, 13, True, "1", 1.5])
def test_invalid_month(value):
    with pytest.raises(AppError):
        resolve_indicator(ID, {"month": value})


def test_precision_isolation_metadata_and_restricted_output():
    data = daily("2023-01-01", "2024-02-01")

    def calculate(precision):
        with localcontext() as ctx:
            ctx.prec = precision
            graph = IndicatorGraph()
            return [graph.read(ID, {}, c) for c in data]

    assert calculate(9) == calculate(70)
    req = AnalysisRequest(
        indicators=[
            dict(key="janeiro", indicator_id=ID, outputs=["mean_return_pct", "sample_count"])
        ]
    )
    metadata = analysis_metadata(req)
    assert metadata["janeiro__mean_return_pct"]["unit"] == "percent"
    assert metadata["janeiro__sample_count"]["unit"] == "count"
    assert metadata["janeiro__sample_count"]["pane"] != metadata["janeiro__mean_return_pct"]["pane"]
    result = simulate_analysis(data, req.model_dump())
    assert set(result["indicators"][-1]["values"]) == set(metadata)
    assert result["summary"] is None and not result["events"] and not result["equity"]


def test_http_worker_selection_snapshot_and_no_orders(client, store, rows):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={
            "indicators": [
                dict(key="mes", indicator_id=ID, parameters={"month": 11}, outputs=["sample_count"])
            ]
        },
    )
    assert response.status_code == 202, response.text
    run = response.json()
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed" and done["summary"] is None
    assert done["series_metadata"] == run["series_metadata"]
    assert set(done["series_metadata"]) == {"mes__sample_count"}
    result = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators").json()["items"]
    assert all(p["values"] == {"mes__sample_count": "0"} for p in result)


def test_calendar_all_twelve_months_match_independent_annex_samples():
    graph = IndicatorGraph()
    rows = parse_candles(REFERENCE["candles"], "1h", 20000)
    for c in rows:
        result = graph.read("SEASONALITY_CALENDAR@1", {}, c)
    assert len(result) == 36
    for case in REFERENCE["calendar_cases"]:
        for metric in ("sample_count", "mean_return_pct", "stddev_sample_pct"):
            value = result[f"m{case['month']:02d}_{metric}"]
            expected = case[metric]
            if expected is None:
                assert value is None
            else:
                assert math.isclose(float(value), expected, rel_tol=1e-9, abs_tol=1e-8)


def test_calendar_prefix_precision_partial_months_and_selected_month_are_identical():
    rows = daily("2023-01-02", "2024-03-01")

    def calculate(precision):
        with localcontext() as ctx:
            ctx.prec = precision
            graph = IndicatorGraph()
            single = IndicatorGraph()
            results = []
            for c in rows:
                values = graph.read("SEASONALITY_CALENDAR@1", {}, c)
                old = single.read(ID, {"month": 2}, c)
                for metric in ("sample_count", "mean_return_pct", "stddev_sample_pct"):
                    assert values["m02_" + metric] == old[metric]
                results.append(values)
            return results

    result = calculate(9)
    assert result == calculate(70)
    assert result[29]["m01_sample_count"] == 0
    assert result[-1]["m01_sample_count"] == 1
    assert result[-1]["m02_sample_count"] == 2
    graph = IndicatorGraph()
    assert [graph.read("SEASONALITY_CALENDAR@1", {}, c) for c in rows[:40]] == result[:40]


def test_calendar_selection_supports_all_36_fields_and_preserves_restrictions():
    from candlelab.domain.indicators.calendar_components import CALENDAR_OUTPUTS
    from pydantic import ValidationError

    full = AnalysisRequest(
        indicators=[
            dict(
                key="ano",
                indicator_id="SEASONALITY_CALENDAR@1",
                outputs=list(reversed(CALENDAR_OUTPUTS)),
            )
        ]
    )
    assert full.indicators[0].outputs is None
    assert len(analysis_metadata(full)) == 36
    selected = AnalysisRequest(
        indicators=[
            dict(
                key="ano",
                indicator_id="SEASONALITY_CALENDAR@1",
                outputs=["m12_sample_count", "m01_mean_return_pct"],
            )
        ]
    )
    meta = analysis_metadata(selected)
    assert set(meta) == {"ano__m01_mean_return_pct", "ano__m12_sample_count"}
    assert meta["ano__m12_sample_count"]["unit"] == "count"
    assert meta["ano__m01_mean_return_pct"]["unit"] == "percent"
    with pytest.raises(ValidationError):
        AnalysisRequest(
            indicators=[
                dict(
                    key="ano",
                    indicator_id="SEASONALITY_CALENDAR@1",
                    outputs=list(CALENDAR_OUTPUTS) + ["m01_sample_count"],
                )
            ]
        )


def test_http_calendar_snapshot_preserves_36_outputs(client, store, rows):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={"indicators": [dict(key="ano", indicator_id="SEASONALITY_CALENDAR@1")]},
    )
    assert response.status_code == 202, response.text
    schema = client.get("/openapi.json").json()
    assert (
        schema["components"]["schemas"]["IndicatorSelection"]["properties"]["outputs"]["anyOf"][0][
            "maxItems"
        ]
        == 36
    )
    run = response.json()
    assert len(run["series_metadata"]) == 36
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed" and done["summary"] is None
    assert done["series_metadata"] == run["series_metadata"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators").json()["items"]
    assert all(len(p["values"]) == 36 for p in points)
    assert all(v == "0" for k, v in points[-1]["values"].items() if k.endswith("_sample_count"))
