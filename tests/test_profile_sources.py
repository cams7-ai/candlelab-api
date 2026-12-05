"""Minute-source profiles align to the prior UTC day on hourly sessions."""

import json
from dataclasses import replace
import pytest
from candlelab.domain.analysis import simulate_analysis
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.profile_sources import profile_source_reader
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.worker import Worker
from conftest import upload, session
from test_profile_components import data, REFERENCE

ID = "PRIOR_DAY_VOLUME_PROFILE@1"
DAY = 86400000


def hourly_rows():
    row = list(REFERENCE["candles"][0])
    start = row[0] + DAY
    return [
        [start + i * 3600000, *row[1:6], start + (i + 1) * 3600000 - 1, *row[7:]] for i in range(24)
    ]


def body(source=None):
    return dict(
        indicators=[
            dict(key="profile", indicator_id=ID, parameters={}, outputs=["poc", "val", "vah"])
        ],
        **({"dataset_sources": {"profile": {"BTCUSDT": source}}} if source else {}),
    )


def test_hourly_levels_match_minute_graph_and_ignore_current_day_future():
    minutes = data()
    graph = IndicatorGraph()
    expected = None
    for c in minutes[:1441]:
        expected = graph.read(ID, {}, c)
    read = profile_source_reader(minutes, {})
    primary = replace(minutes[1440], close_time_ms=minutes[1440].open_time_ms + 3599999)
    assert read(primary) == expected
    assert (
        read(
            replace(
                primary,
                open_time_ms=primary.open_time_ms + 23 * 3600000,
                close_time_ms=primary.open_time_ms + DAY - 1,
            )
        )
        == expected
    )
    changed = minutes[:1440] + [replace(c, high=c.high + 1000) for c in minutes[1440:]]
    assert profile_source_reader(changed, {})(primary) == expected
    request = body("minute-source")
    result = simulate_analysis([primary], request, analysis_sources={"profile": iter(minutes)})
    assert set(result["indicators"][0]["values"]) == {
        "profile__poc",
        "profile__val",
        "profile__vah",
    }
    assert (
        simulate_analysis([primary], request, analysis_sources={"profile": iter(minutes[:1440])})
        == result
    )


@pytest.mark.parametrize(
    "source", [lambda d: d[1:1440], lambda d: d[:50] + d[51:1440], lambda d: d[:1439]]
)
def test_rejects_incomplete_previous_days(source):
    minutes = data()
    with pytest.raises(AppError, match="dia UTC anterior"):
        profile_source_reader(source(minutes), {})(minutes[1440])


def test_api_catalog_binding_worker_snapshot_and_retention(client, store):
    main = upload(client, hourly_rows(), interval="1h").json()
    source = upload(client, REFERENCE["candles"][:1440], interval="1m").json()
    sess = session(client, main["id"]).json()
    catalog = client.get("/api/v1/indicators").json()["items"]
    assert next(item for item in catalog if item["id"] == ID)["required_interval"] == "1m"
    response = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=body(source["id"]))
    assert response.status_code == 202, response.text
    run = response.json()
    snapshot = json.loads(run["policy"]["analysis_sources"])["profile"]["BTCUSDT"]
    assert snapshot["content_hash"] == source["content_hash"]
    assert snapshot["interval"] == "1m"
    assert Worker(store).once()
    completed = client.get("/api/v1/runs/" + run["id"]).json()
    assert completed["status"] == "completed", completed["error"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators").json()["items"]
    assert len(points) == 24
    assert all(p["values"] == points[0]["values"] for p in points)
    assert float(points[0]["values"]["profile__poc"]) == pytest.approx(REFERENCE["expected"]["poc"])
    assert client.delete("/api/v1/datasets/" + source["id"]).status_code == 409


@pytest.mark.parametrize("source_kind", ["missing", "wrong_symbol", "wrong_interval", "coverage"])
def test_api_rejects_invalid_sources_before_queue(client, store, source_kind):
    main = upload(client, hourly_rows(), interval="1h").json()
    sess = session(client, main["id"]).json()
    source_id = None
    if source_kind == "wrong_interval":
        source_id = main["id"]
    elif source_kind != "missing":
        rows = (
            REFERENCE["candles"][:1440]
            if source_kind == "wrong_symbol"
            else REFERENCE["candles"][1:1440]
        )
        source_id = upload(
            client,
            rows,
            interval="1m",
            symbol="ETHUSDT" if source_kind == "wrong_symbol" else "BTCUSDT",
        ).json()["id"]
    response = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=body(source_id))
    assert response.status_code == 422, response.text
    assert store.db.runs.count_documents({}) == 0
