"""A saved window bounds the whole analysis and the prior-day minute source."""

import json
from copy import deepcopy
import pytest
from candlelab.worker import Worker
from candlelab.infrastructure.analysis_cache import AnalysisCache
from conftest import session, upload
from test_profile_components import REFERENCE

DAY = 86400000
HOUR = 3600000


def setup(client, complete=False):
    prior = REFERENCE["candles"][:1440]
    second = deepcopy(prior)
    for row in second:
        row[0] += DAY
        row[6] += DAY
    start = prior[0][0] + DAY
    row = prior[0]
    hours = [[start + i * HOUR, *row[1:6], start + (i + 1) * HOUR - 1, *row[7:]] for i in range(48)]
    main = upload(client, hours, interval="1h").json()
    source = upload(client, prior + second if complete else prior, interval="1m").json()
    sess = session(client, main["id"]).json()
    path = f"/api/v1/sessions/{sess['id']}"
    window = client.post(
        path + "/time-windows",
        json=dict(
            name="Janela recente", start_time_ms=start + 10 * HOUR, end_time_ms=start + 15 * HOUR
        ),
    ).json()
    body = dict(
        indicators=[dict(key="profile", indicator_id="PRIOR_DAY_VOLUME_PROFILE@1", parameters={})],
        dataset_sources={"profile": {"BTCUSDT": source["id"]}},
    )
    return path, main, source, window, body


def test_short_window_accepts_one_prior_day_and_remains_reproducible_after_deleting_window(
    client, store
):
    path, main, source, window, body = setup(client)
    assert client.post(path + "/analyses", json=body).status_code == 422
    body["time_window_id"] = window["id"]
    body["indicators"].append(dict(key="average", indicator_id="SMA@1", parameters={"period": 2}))
    response = client.post(path + "/analyses", json=body)
    assert response.status_code == 202, response.text
    run = response.json()
    snapshot = json.loads(run["policy"]["analysis_time_window"])
    assert snapshot["id"] == window["id"] and snapshot["name"] == "Janela recente"
    assert snapshot["candle_count"] == 6
    assert snapshot["first_open_time_ms"] == window["start_time_ms"]
    assert snapshot["last_open_time_ms"] == window["end_time_ms"]
    assert json.loads(run["parameters"]["indicators_json"])["time_window_id"] == window["id"]
    assert client.delete(path + "/time-windows/" + window["id"]).status_code == 204
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed", final["error"]
    assert final["processed_candles"] == 6
    assert final["policy"]["analysis_time_window"] == run["policy"]["analysis_time_window"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators").json()["items"]
    assert [p["open_time_ms"] for p in points] == [
        window["start_time_ms"] + i * HOUR for i in range(6)
    ]
    assert all(
        float(p["values"]["profile__poc"]) == pytest.approx(REFERENCE["expected"]["poc"])
        for p in points
    )
    assert points[0]["values"]["average__value"] is None
    assert points[1]["values"]["average__value"] is not None
    assert client.get("/api/v1/datasets/" + main["id"]).json()["candle_count"] == 48
    assert client.get("/api/v1/datasets/" + source["id"]).json()["candle_count"] == 1440


def test_no_window_preserves_full_session_and_omits_optional_request_field(client, store):
    path, main, source, window, body = setup(client, complete=True)
    response = client.post(path + "/analyses", json=body)
    assert response.status_code == 202, response.text
    run = response.json()
    assert "analysis_time_window" not in run["policy"]
    assert "time_window_id" not in json.loads(run["parameters"]["indicators_json"])
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed", final["error"]
    assert final["processed_candles"] == 48


@pytest.mark.parametrize("bad", ["missing", "other_session", "empty", "no_profile"])
def test_invalid_windows_are_rejected_before_queuing(client, store, bad):
    path, main, source, window, body = setup(client)
    body["time_window_id"] = window["id"]
    if bad == "missing":
        body["time_window_id"] = "missing"
    if bad == "other_session":
        other = session(client, main["id"], name="Outra").json()
        path = f"/api/v1/sessions/{other['id']}"
    if bad == "empty":
        store.db.session_time_windows.update_one(
            {"id": window["id"]},
            {
                "$set": {
                    "start_time_ms": main["last_open_time_ms"] + DAY,
                    "end_time_ms": main["last_open_time_ms"] + 2 * DAY,
                }
            },
        )
    if bad == "no_profile":
        body["indicators"] = [dict(key="profile", indicator_id="SMA@1", parameters={})]
        body.pop("dataset_sources")
    response = client.post(path + "/analyses", json=body)
    assert response.status_code == (404 if bad in {"missing", "other_session"} else 422), (
        response.text
    )
    assert store.db.runs.count_documents({}) == 0


def test_window_bounds_are_inclusive_by_candle_open_and_part_of_cache_key(client, store, settings):
    path, main, source, window, body = setup(client)
    store.db.session_time_windows.update_one(
        {"id": window["id"]}, {"$inc": {"start_time_ms": 1, "end_time_ms": HOUR - 1}}
    )
    body["time_window_id"] = window["id"]
    response = client.post(path + "/analyses", json=body)
    assert response.status_code == 202, response.text
    job = response.json()
    saved = json.loads(job["policy"]["analysis_time_window"])
    assert saved["candle_count"] == 5
    assert saved["first_open_time_ms"] == window["start_time_ms"] + HOUR
    assert saved["last_open_time_ms"] == window["end_time_ms"]
    changed = deepcopy(job)
    changed["policy"].pop("analysis_time_window")
    cache = AnalysisCache(settings)
    assert cache.key(job, main) != cache.key(changed, main)


def test_minute_session_can_use_its_own_dataset_as_prior_day_source_for_window(client, store):
    main = upload(client, REFERENCE["candles"], interval="1m").json()
    sess = session(client, main["id"]).json()
    path = f"/api/v1/sessions/{sess['id']}"
    start = REFERENCE["candles"][1440][0]
    window = client.post(
        path + "/time-windows",
        json=dict(name="Primeira hora", start_time_ms=start, end_time_ms=start + 59 * 60000),
    ).json()
    body = dict(
        time_window_id=window["id"],
        indicators=[dict(key="profile", indicator_id="PRIOR_DAY_VOLUME_PROFILE@1", parameters={})],
    )
    assert client.post(path + "/analyses", json=body).status_code == 422
    body["dataset_sources"] = {"profile": {"BTCUSDT": main["id"]}}
    response = client.post(path + "/analyses", json=body)
    assert response.status_code == 202, response.text
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + response.json()["id"]).json()
    assert final["status"] == "completed", final["error"]
    assert final["processed_candles"] == 60
