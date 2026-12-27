from copy import deepcopy

import pytest

from conftest import upload, session


def auxiliary_rows(rows, duration=60_000):
    start, stop = rows[0][0], rows[-1][6] + 1
    result = []
    for time in range(start, stop, duration):
        row = deepcopy(rows[0])
        row[0], row[6] = time, time + duration - 1
        result.append(row)
    return result


def test_visual_link_is_persisted_and_session_specific(client, store, rows):
    main = upload(client, rows).json()
    auxiliary = upload(client, auxiliary_rows(rows), "1m").json()
    url = f"/api/v1/datasets/{main['id']}/visual-sources"
    assert client.post(url, json={"dataset_id": auxiliary["id"]}).status_code == 200
    assert client.post(url, json={"dataset_id": auxiliary["id"]}).status_code == 200
    assert len(client.get(url).json()["items"]) == 1
    assert upload(client, auxiliary_rows(rows), "1m").json()["id"] == auxiliary["id"]
    old = session(client, main["id"]).json()
    visual = session(client, main["id"], visual_dataset_id=auxiliary["id"]).json()
    assert (
        client.get(f"/api/v1/sessions/{visual['id']}").json()["visual_dataset_id"]
        == auxiliary["id"]
    )
    assert client.get(f"/api/v1/sessions/{old['id']}").json()["visual_dataset_id"] is None
    assert client.delete(f"/api/v1/datasets/{auxiliary['id']}").status_code == 409
    client.delete(f"/api/v1/sessions/{visual['id']}")
    assert client.delete(f"/api/v1/datasets/{auxiliary['id']}").status_code == 204
    assert client.get(url).json()["items"] == []


def test_reject_short_coverage_and_wrong_asset(client, rows):
    main = upload(client, rows).json()
    short = upload(client, auxiliary_rows(rows)[:-1], "1m").json()
    wrong = upload(client, auxiliary_rows(rows), "1m", "ETHUSDT").json()
    for item in (short, wrong, main):
        response = session(client, main["id"], visual_dataset_id=item["id"])
        assert response.status_code == 422
        assert response.json()["error"]["details"][0]["field"] == "visual_dataset_id"
    assert client.get(f"/api/v1/datasets/{main['id']}").status_code == 200


@pytest.mark.parametrize("problem", ["gap", "duplicate", "order", "utc"])
def test_auxiliary_import_rejects_invalid_sequence(client, rows, problem):
    auxiliary = auxiliary_rows(rows)
    if problem == "gap":
        auxiliary.pop(1)
    elif problem == "duplicate":
        auxiliary.insert(1, auxiliary[0])
    elif problem == "order":
        auxiliary[0], auxiliary[1] = auxiliary[1], auxiliary[0]
    else:
        auxiliary[0][0] += 1
    assert upload(client, auxiliary, "1m").status_code == 422


@pytest.mark.parametrize(
    ("interval", "duration"), [("3m", 180_000), ("15m", 900_000), ("30m", 1_800_000)]
)
def test_secondary_import_and_full_last_hour(client, rows, interval, duration):
    hourly = deepcopy(rows[:2])
    start = hourly[0][0] // 3_600_000 * 3_600_000
    for index, row in enumerate(hourly):
        row[0] = start + index * 3_600_000
        row[6] = row[0] + 3_600_000 - 1
    main = upload(client, hourly, "1h").json()
    aux = upload(client, auxiliary_rows(hourly, duration), interval).json()
    assert session(client, main["id"], visual_dataset_id=aux["id"]).status_code == 201


def test_visual_binding_does_not_change_execution_or_results(client, store, rows):
    from candlelab.worker import Worker

    main = upload(client, rows).json()
    aux = upload(client, auxiliary_rows(rows), "1m").json()
    regular = session(client, main["id"]).json()
    visual = session(client, main["id"], visual_dataset_id=aux["id"]).json()
    result = []
    for item in (regular, visual):
        run = client.post(
            f"/api/v1/sessions/{item['id']}/runs",
            json={
                "strategy_id": "SMA_CROSS@1",
                "parameters": {"short_window": 2, "long_window": 3},
            },
        ).json()
        assert "intrabar_dataset_id" not in run["policy"]
        assert Worker(store).once()
        completed = client.get(f"/api/v1/runs/{run['id']}").json()
        assert completed["status"] == "completed"
        series = {}
        for kind in ("events", "equity", "indicators"):
            points = client.get(
                f"/api/v1/runs/{run['id']}/series", params={"kind": kind, "limit": 1000}
            ).json()["items"]
            series[kind] = [
                {k: v for k, v in point.items() if k not in ("id", "run_id")} for point in points
            ]
        result.append((completed["summary"], completed["policy"], series))
    assert result[0] == result[1]
