import pytest

from conftest import session, upload
from candlelab.domain.errors import AppError
from candlelab.infrastructure.store import MongoStore


def setup_session(client, rows):
    dataset = upload(client, rows).json()
    return session(client, dataset["id"]).json(), dataset


def payload(rows, **extra):
    return {
        "name": " Abertura ",
        "start_time_ms": rows[0][0],
        "end_time_ms": rows[1][0],
        **extra,
    }


def test_create_list_paginate_delete_and_session_isolation(client, store, rows):
    first, dataset = setup_session(client, rows)
    second = session(client, dataset["id"], name="Outra").json()
    path = f"/api/v1/sessions/{first['id']}/time-windows"
    assert client.get(path).json()["items"] == []
    saved = client.post(path, json=payload(rows))
    assert saved.status_code == 201
    saved = saved.json()
    assert saved["name"] == "Abertura"
    assert saved["session_id"] == first["id"]
    assert store.db.session_time_windows.find_one({"id": saved["id"]})
    # A new store instance reads the same durable Mongo document.
    reopened = MongoStore(store.settings, store.db)
    assert reopened.page("session_time_windows", {"session_id": first["id"]}, 10)["items"] == [
        saved
    ]
    client.post(path, json=payload(rows, name="Fechamento", end_time_ms=rows[2][0]))
    page = client.get(path + "?limit=1").json()
    assert len(page["items"]) == 1
    following = client.get(path, params={"limit": 1, "cursor": page["next_cursor"]}).json()
    assert len(following["items"]) == 1
    assert following["items"][0]["id"] != page["items"][0]["id"]
    other = f"/api/v1/sessions/{second['id']}/time-windows"
    assert client.get(other).json()["items"] == []
    assert client.delete(other + "/" + saved["id"]).status_code == 404
    assert client.delete(path + "/" + saved["id"]).status_code == 204
    assert client.delete(path + "/" + saved["id"]).status_code == 404
    assert client.get(f"/api/v1/datasets/{dataset['id']}/candles").json()["items"]
    assert client.delete(f"/api/v1/sessions/{first['id']}").status_code == 204
    assert store.db.session_time_windows.count_documents({"session_id": first["id"]}) == 0
    assert client.get(other).status_code == 200


@pytest.mark.parametrize(
    "override",
    [
        {"name": "   "},
        {"name": "x" * 201},
        {"start_time_ms": -1},
        {"start_time_ms": True},
        {"start_time_ms": 0.5},
        {"end_time_ms": 0},
        {"start_time_ms": 0, "end_time_ms": 0},
        {"end_time_ms": 10**18},
    ],
)
def test_rejects_invalid_window(client, rows, override):
    first, _ = setup_session(client, rows)
    path = f"/api/v1/sessions/{first['id']}/time-windows"
    assert client.post(path, json=payload(rows, **override)).status_code == 422
    assert client.get(path).json()["items"] == []


def test_inclusive_single_candle_and_unknown_session(client, rows):
    first, _ = setup_session(client, rows)
    body = payload(rows, end_time_ms=rows[0][0])
    assert client.post(f"/api/v1/sessions/{first['id']}/time-windows", json=body).status_code == 201
    assert client.post("/api/v1/sessions/missing/time-windows", json=body).status_code == 404
    assert client.get("/api/v1/sessions/missing/time-windows").status_code == 404
    assert client.delete("/api/v1/sessions/missing/time-windows/missing").status_code == 404


def test_cleanup_if_session_disappears_during_save(client, store, rows, monkeypatch):
    first, _ = setup_session(client, rows)
    original = store.db.session_time_windows.insert_one

    def insert_and_delete(doc):
        result = original(doc)
        store.delete_session(first["id"])
        return result

    monkeypatch.setattr(store.db.session_time_windows, "insert_one", insert_and_delete)
    with pytest.raises(AppError):
        store.create_time_window(first["id"], payload(rows))
    assert store.db.session_time_windows.count_documents({}) == 0


def test_rejects_same_interval_with_different_names_and_allows_other_session(client, rows):
    first, dataset = setup_session(client, rows)
    other = session(client, dataset["id"], name="Outra").json()
    path = f"/api/v1/sessions/{first['id']}/time-windows"
    saved = client.post(path, json=payload(rows)).json()
    for name in ("Abertura", "Outro nome"):
        response = client.post(path, json=payload(rows, name=name))
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "TIME_WINDOW_EXISTS"
    assert client.get(path).json()["items"] == [saved]
    assert (
        client.post(f"/api/v1/sessions/{other['id']}/time-windows", json=payload(rows)).status_code
        == 201
    )
    # Overlap is allowed when either boundary differs.
    assert client.post(path, json=payload(rows, end_time_ms=rows[2][0])).status_code == 201
    assert client.post(path, json=payload(rows, start_time_ms=rows[1][0])).status_code == 201
    assert client.delete(path + "/" + saved["id"]).status_code == 204
    assert client.post(path, json=payload(rows)).status_code == 201


def test_recognizes_legacy_duplicates_without_removing_them(client, store, rows):
    first, _ = setup_session(client, rows)
    for index in range(2):
        store.db.session_time_windows.insert_one(
            {
                "id": f"legacy-{index}",
                "session_id": first["id"],
                **payload(rows),
                "created_at": "2026-12-04T00:00:00Z",
            }
        )
    store.indexes()
    response = client.post(f"/api/v1/sessions/{first['id']}/time-windows", json=payload(rows))
    assert response.status_code == 409
    assert store.db.session_time_windows.count_documents({"session_id": first["id"]}) == 2


def test_unique_primary_key_guards_racing_creation(client, store, rows, monkeypatch):
    first, _ = setup_session(client, rows)
    saved = store.create_time_window(first["id"], payload(rows))
    original = store.db.session_time_windows.find_one

    def stale_lookup(query, *args, **kwargs):
        # Both callers could observe no match before either insert completes.
        if query == {
            "session_id": first["id"],
            "start_time_ms": rows[0][0],
            "end_time_ms": rows[1][0],
        }:
            return None
        return original(query, *args, **kwargs)

    monkeypatch.setattr(store.db.session_time_windows, "find_one", stale_lookup)
    with pytest.raises(AppError) as conflict:
        store.create_time_window(first["id"], payload(rows, name="Concorrente"))
    assert conflict.value.status == 409
    assert conflict.value.code == "TIME_WINDOW_EXISTS"
    assert store.db.session_time_windows.count_documents({"session_id": first["id"]}) == 1
    assert original({"id": saved["id"]})["name"] == saved["name"]
