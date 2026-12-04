"""Independent ratio annex plus full-window, doji and denominator-zero edge cases."""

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
        (Path(__file__).parent / "fixtures/report_bar_ratio_reference.json.gz").read_bytes()
    )
)
ID = "ADVANCE_DECLINE_BARS@1"


def bodies(closes):
    return [
        replace(c, close=D(close), high=D(1000), low=D(1))
        for c, close in zip(candles([100] * len(closes)), closes)
    ]


def test_annex_ratio_and_independent_counts_for_every_candle():
    graph = IndicatorGraph()
    for i, c in enumerate(parse_candles(REFERENCE["candles"], "1h", 2000)):
        result = graph.read(ID, {}, c)
        for key, expected_values in REFERENCE["series"].items():
            expected = expected_values[i]
            if expected is None:
                assert result[key] is None, (i, key)
            else:
                assert result[key] is not None and math.isclose(
                    float(result[key]), expected, rel_tol=1e-9, abs_tol=1e-8
                ), (i, key)


def test_manual_body_counts_dojis_occupy_slots_and_eviction():
    graph = IndicatorGraph()
    observed = [graph.read(ID, {"period": 3}, c) for c in bodies([101, 99, 100, 101, 102, 103, 99])]
    assert observed[0] == observed[1] == dict(value=None, advances=None, declines=None)
    assert observed[2] == observed[3] == dict(value=D(1), advances=D(1), declines=D(1))
    assert observed[4] == dict(value=None, advances=D(2), declines=D(0))
    assert observed[5] == dict(value=None, advances=D(3), declines=D(0))
    assert observed[6] == dict(value=D(2), advances=D(2), declines=D(1))


def test_zero_numerator_zero_denominator_dojis_and_period_one():
    for closes, expected in [
        ([99] * 3, dict(value=D(0), advances=D(0), declines=D(3))),
        ([100] * 3, dict(value=None, advances=D(0), declines=D(0))),
        ([101] * 3, dict(value=None, advances=D(3), declines=D(0))),
    ]:
        graph = IndicatorGraph()
        for c in bodies(closes):
            result = graph.read(ID, {"period": 3}, c)
        assert result == expected
    graph = IndicatorGraph()
    observed = [graph.read(ID, {"period": 1}, c) for c in bodies([101, 100, 99])]
    assert observed[-1] == dict(value=D(0), advances=D(0), declines=D(1))
    assert observed[0]["value"] is None and observed[1]["advances"] == 0


def test_direction_uses_open_not_previous_close_and_ignores_body_size_volume():
    graph = IndicatorGraph()
    rows = bodies([200, 101, 99])
    observed = [graph.read(ID, {"period": 3}, c) for c in rows]
    assert observed[-1]["value"] == 2
    other = IndicatorGraph()
    changed = [replace(c, base_volume=D(0)) for c in bodies([101, 999, 1])]
    assert [other.read(ID, {"period": 3}, c) for c in changed][-1] == observed[-1]


def test_causal_prefix_precision_and_isolation():
    rows = bodies([101, 99, 99, 101, 100, 99, 102] * 10)

    def calculate(data, precision):
        with localcontext() as ctx:
            ctx.prec = precision
            graph = IndicatorGraph()
            return [graph.read(ID, {"period": 5}, c) for c in data]

    full = calculate(rows, 9)
    assert full == calculate(rows, 70)
    assert calculate(rows[:24], 9) == full[:24]
    changed = rows[:24] + [replace(c, close=D(500)) for c in rows[24:]]
    assert calculate(changed, 9)[:24] == full[:24]
    assert calculate(rows[24:], 9)[0]["value"] is None


@pytest.mark.parametrize("period", [0, 10001, True, "20", 1.5])
def test_invalid_period(period):
    with pytest.raises(AppError):
        resolve_indicator(ID, {"period": period})


def test_metadata_separates_ratio_and_counts_and_output_selection():
    req = AnalysisRequest(indicators=[dict(key="barras", indicator_id=ID)])
    meta = analysis_metadata(req)
    assert meta["barras__value"]["unit"] == "ratio"
    assert meta["barras__advances"]["unit"] == "count"
    assert meta["barras__value"]["pane"] != meta["barras__advances"]["pane"]
    assert meta["barras__advances"]["pane"] == meta["barras__declines"]["pane"]
    selected = AnalysisRequest(indicators=[dict(key="barras", indicator_id=ID, outputs=["value"])])
    assert set(analysis_metadata(selected)) == {"barras__value"}


def test_http_worker_preserves_snapshot_selected_output_and_no_financial_series(
    client, store, rows
):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={
            "indicators": [
                dict(key="barras", indicator_id=ID, parameters={"period": 3}, outputs=["value"])
            ]
        },
    )
    assert response.status_code == 202, response.text
    run = response.json()
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed" and done["summary"] is None
    assert done["series_metadata"] == run["series_metadata"] and set(done["series_metadata"]) == {
        "barras__value"
    }
    assert (
        done["parameters"] == run["parameters"] and done["dataset_snapshot"]["id"] == dataset["id"]
    )
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators").json()["items"]
    assert len(points) == len(rows) and all(set(p["values"]) == {"barras__value"} for p in points)
    for kind in ("events", "equity", "ledger"):
        assert store.db.series.count_documents(dict(run_id=run["id"], kind=kind)) == 0
