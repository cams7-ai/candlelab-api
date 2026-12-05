"""Auxiliary minute streams publish only completed, matching main bars."""

import json
from dataclasses import replace
from decimal import Decimal
import pytest
from candlelab.domain.analysis import simulate_analysis
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.intrabar_sources import INTRABAR_IDS, intrabar_source_reader
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.worker import Worker
from conftest import upload, session
from test_profile_components import data, REFERENCE


def primary(minutes, size):
    return [
        replace(minutes[i], close_time_ms=minutes[i + size - 1].close_time_ms)
        for i in range(0, len(minutes) - size + 1, size)
    ]


@pytest.mark.parametrize("indicator_id", sorted(INTRABAR_IDS))
@pytest.mark.parametrize("size", [5, 60])
def test_matches_minute_graph_at_main_close_and_is_prefix_causal(indicator_id, size):
    minutes = data()[:120]
    main = primary(minutes, size)
    graph = IndicatorGraph()
    expected = [graph.read(indicator_id, {"aggregate_minutes": size}, c) for c in minutes]
    read = intrabar_source_reader(minutes, indicator_id, {"aggregate_minutes": size})
    actual = [read(c) for c in main]
    assert actual == expected[size - 1 :: size]
    changed = minutes[:size] + [replace(c, high=c.high + Decimal(1000)) for c in minutes[size:]]
    assert (
        intrabar_source_reader(changed, indicator_id, {"aggregate_minutes": size})(main[0])
        == actual[0]
    )
    assert (
        intrabar_source_reader(minutes[:size], indicator_id, {"aggregate_minutes": size})(main[0])
        == actual[0]
    )
    request = dict(
        indicators=[
            dict(
                key="study",
                indicator_id=indicator_id,
                parameters={"aggregate_minutes": size},
                outputs=["bar_open_time_ms"],
            )
        ],
        dataset_sources={"study": {"BTCUSDT": "minutes"}},
    )
    result = simulate_analysis(main, request, analysis_sources={"study": iter(minutes)})
    assert all(
        set(point["values"]) == {"study__bar_open_time_ms"} for point in result["indicators"]
    )


@pytest.mark.parametrize("bad", ["gap", "duplicate", "end", "start", "duration"])
def test_rejects_missing_unordered_or_nonminute_sources(bad):
    minutes = data()[:60]
    main = primary(minutes, 60)[0]
    source = {
        "gap": minutes[:10] + minutes[11:],
        "duplicate": minutes[:10] + minutes[9:],
        "end": minutes[:-1],
        "start": minutes[1:],
        "duration": [replace(minutes[0], close_time_ms=minutes[0].close_time_ms + 1)] + minutes[1:],
    }[bad]
    with pytest.raises(AppError):
        intrabar_source_reader(source, "VOLUME_DELTA_INTRABAR@1", {})(main)


def test_cvd_requires_observed_midnight_and_main_aggregation_must_match():
    minutes = data()[:120]
    with pytest.raises(AppError, match="meia-noite"):
        intrabar_source_reader(minutes[60:], "CVD_INTRABAR@1", {})(primary(minutes, 60)[1])
    with pytest.raises(AppError, match="coincidir"):
        intrabar_source_reader(minutes, "VOLUME_DELTA_INTRABAR@1", {"aggregate_minutes": 5})(
            primary(minutes, 60)[0]
        )


@pytest.mark.parametrize("indicator_id", sorted(INTRABAR_IDS))
@pytest.mark.parametrize("size,interval", [(5, "5m"), (60, "1h")])
def test_api_worker_sources_snapshots_and_selected_outputs(
    client, store, indicator_id, size, interval
):
    rows = REFERENCE["candles"][:120]
    main_rows = [
        [rows[i][0], *rows[i][1:6], rows[i + size - 1][6], *rows[i][7:]]
        for i in range(0, 120, size)
    ]
    main = upload(client, main_rows, interval=interval).json()
    source = upload(client, rows, interval="1m").json()
    sess = session(client, main["id"]).json()
    request = dict(
        indicators=[
            dict(
                key="study",
                indicator_id=indicator_id,
                parameters={"aggregate_minutes": size},
                outputs=["bar_open_time_ms"],
            )
        ],
        dataset_sources={"study": {"BTCUSDT": source["id"]}},
    )
    response = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=request)
    assert response.status_code == 202, response.text
    run = response.json()
    assert (
        json.loads(run["policy"]["analysis_sources"])["study"]["BTCUSDT"]["content_hash"]
        == source["content_hash"]
    )
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed", final["error"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators").json()["items"]
    assert len(points) == 120 // size
    assert all(
        int(p["values"]["study__bar_open_time_ms"]) == row[0] for p, row in zip(points, main_rows)
    )


def test_api_rejects_mismatched_aggregation_and_worker_checks_hash(client, store):
    rows = REFERENCE["candles"][:60]
    main_row = [rows[0][0], *rows[0][1:6], rows[-1][6], *rows[0][7:]]
    main = upload(client, [main_row], interval="1h").json()
    source = upload(client, rows, interval="1m").json()
    sess = session(client, main["id"]).json()
    request = dict(
        indicators=[
            dict(key="study", indicator_id="CVD_INTRABAR@1", parameters={"aggregate_minutes": 5})
        ],
        dataset_sources={"study": {"BTCUSDT": source["id"]}},
    )
    path = f"/api/v1/sessions/{sess['id']}/analyses"
    assert client.post(path, json=request).status_code == 422
    assert store.db.runs.count_documents({}) == 0
    request["indicators"][0]["parameters"]["aggregate_minutes"] = 60
    response = client.post(path, json=request)
    assert response.status_code == 202, response.text
    store.db.datasets.update_one({"id": source["id"]}, {"$set": {"content_hash": "changed"}})
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + response.json()["id"]).json()
    assert final["status"] == "failed"
    assert final["error"]["error"]["code"] == "SOURCE_CHANGED"


@pytest.mark.parametrize(
    "indicator_id",
    ["RETURN_CORRELATION@1", "CORRELATION@2", "BREADTH_LINE@1", "BREADTH_RATIO@1", "BREADTH_CVI@1"],
)
def test_multiasset_sources_trim_extra_candles_to_main_timestamps(
    client, store, rows, indicator_id
):
    main = upload(client, rows[1:-1]).json()
    eth = upload(client, rows, symbol="ETHUSDT").json()
    btc = upload(client, rows).json()
    sess = session(client, main["id"]).json()
    breadth = indicator_id.startswith("BREADTH_")
    parameters = {"universe_json": '["BTCUSDT","ETHUSDT"]'} if breadth else {"period": 2}
    bindings = {"BTCUSDT": btc["id"], "ETHUSDT": eth["id"]} if breadth else {"ETHUSDT": eth["id"]}
    request = dict(
        indicators=[dict(key="study", indicator_id=indicator_id, parameters=parameters)],
        dataset_sources={"study": bindings},
    )
    response = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=request)
    assert response.status_code == 202, response.text
    run = response.json()
    saved = json.loads(run["parameters"]["indicators_json"])["indicators"][0]["parameters"]
    assert (
        len(json.loads(saved["snapshot_json" if breadth else "comparison_json"])) == len(rows) - 2
    )
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed", final["error"]
