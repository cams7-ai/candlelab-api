import json

import pytest

from conftest import upload, session
from test_visual_candles import auxiliary_rows


def pair(client, rows):
    main = upload(client, rows).json()
    aux = upload(client, auxiliary_rows(rows), "1m").json()
    root = f"/api/v1/datasets/{main['id']}/visual-sources"
    assert client.post(root, json={"dataset_id": aux["id"]}).status_code == 200
    return main, aux, root + "/" + aux["id"]


def test_delete_secondary_removes_candles_links_and_unused_visual_selection(client, store, rows):
    main, aux, url = pair(client, rows)
    visual = session(client, main["id"], visual_dataset_id=aux["id"]).json()
    assert client.get(url + "/usage").json() == {
        "runs": [],
        "primary_sessions": [],
        "reused": False,
        "unlink_only": False,
        "shared": False,
    }
    assert client.delete(url).status_code == 204
    assert client.get(f"/api/v1/datasets/{aux['id']}").status_code == 404
    assert client.get(f"/api/v1/datasets/{main['id']}").status_code == 200
    assert store.db.candles.count_documents({"dataset_id": aux["id"]}) == 0
    assert store.db.acquisitions.count_documents({"dataset_id": aux["id"]}) == 0
    assert store.db.visual_sources.count_documents({"auxiliary_id": aux["id"]}) == 0
    assert client.get(f"/api/v1/sessions/{visual['id']}").json()["visual_dataset_id"] is None


@pytest.mark.parametrize("status", ["queued", "running", "completed", "failed"])
def test_delete_secondary_blocks_any_processing_status(client, store, rows, status):
    main, aux, url = pair(client, rows)
    visual = session(client, main["id"], visual_dataset_id=aux["id"]).json()
    store.db.runs.insert_one({"id": "linked", "session_id": visual["id"], "status": status})
    assert len(client.get(url + "/usage").json()["runs"]) == 1
    assert client.delete(url).status_code == 409
    assert client.get(f"/api/v1/datasets/{aux['id']}").status_code == 200
    assert store.db.visual_sources.count_documents({"auxiliary_id": aux["id"]}) == 1


@pytest.mark.parametrize("reference", ["analysis", "intrabar", "snapshot"])
def test_delete_secondary_blocks_use_outside_selected_main(client, store, rows, reference):
    main, aux, url = pair(client, rows)
    run = {"id": "external-use", "session_id": "another-session", "status": "completed"}
    if reference == "analysis":
        run["policy"] = {
            "analysis_sources": json.dumps({"indicator": {"BTCUSDT": {"id": aux["id"]}}})
        }
    elif reference == "intrabar":
        run["policy"] = {"intrabar_dataset_id": aux["id"]}
    else:
        run["session_snapshot"] = {"visual_dataset_id": aux["id"]}
    store.db.runs.insert_one(run)
    assert len(client.get(url + "/usage").json()["runs"]) == 1
    assert client.delete(url).status_code == 409


def test_delete_secondary_blocks_primary_sessions(client, rows):
    main, aux, url = pair(client, rows)
    primary = session(client, aux["id"]).json()
    usage = client.get(url + "/usage").json()
    assert usage["primary_sessions"][0]["id"] == primary["id"]
    assert client.delete(url).status_code == 409


def test_delete_secondary_rechecks_racing_processing(client, store, rows, monkeypatch):
    main, aux, url = pair(client, rows)
    visual = session(client, main["id"], visual_dataset_id=aux["id"]).json()
    original = store.db.datasets.find_one_and_update

    def race(*args, **kwargs):
        result = original(*args, **kwargs)
        store.db.runs.insert_one({"id": "racing", "session_id": visual["id"], "status": "queued"})
        return result

    monkeypatch.setattr(store.db.datasets, "find_one_and_update", race)
    assert client.delete(url).status_code == 409
    assert client.get(f"/api/v1/datasets/{aux['id']}").status_code == 200


def test_delete_requires_existing_link(client, rows):
    main, aux, url = pair(client, rows)
    wrong = url.replace(main["id"], aux["id"], 1)
    assert client.delete(wrong).status_code == 404
    assert client.get(f"/api/v1/datasets/{aux['id']}").status_code == 200


def test_run_cannot_retain_secondary_deleted_during_insertion(client, store, rows, monkeypatch):
    from candlelab.domain.errors import AppError

    main, aux, url = pair(client, rows)
    visual = session(client, main["id"], visual_dataset_id=aux["id"]).json()
    original = store.db.runs.insert_one

    def race(document, *args, **kwargs):
        store.delete_visual_source(main["id"], aux["id"])
        return original(document, *args, **kwargs)

    monkeypatch.setattr(store.db.runs, "insert_one", race)
    with pytest.raises(AppError):
        store.create_run(visual["id"], "SMA_CROSS@1", {}, None, {})
    assert store.db.runs.count_documents({"session_id": visual["id"]}) == 0


@pytest.mark.parametrize("legacy", [False, True])
def test_reused_source_unlinks_even_when_processing_exists(client, store, rows, legacy):
    main, aux, url = pair(client, rows)
    store.db.visual_sources.update_one(
        {"main_id": main["id"], "auxiliary_id": aux["id"]},
        {"$unset": {"reused": ""}} if legacy else {"$set": {"reused": True}},
    )
    visual = session(client, main["id"], visual_dataset_id=aux["id"]).json()
    store.db.runs.insert_one({"id": "protected", "session_id": visual["id"], "status": "completed"})
    usage = client.get(url + "/usage").json()
    assert usage["unlink_only"] is True
    assert client.delete(url).status_code == 204
    assert client.get(f"/api/v1/datasets/{aux['id']}").status_code == 200
    assert store.db.candles.count_documents({"dataset_id": aux["id"]}) > 0
    assert store.db.runs.count_documents({"id": "protected"}) == 1
    assert client.get(f"/api/v1/sessions/{visual['id']}").json()["visual_dataset_id"] == aux["id"]
    assert (
        store.db.visual_sources.count_documents({"main_id": main["id"], "auxiliary_id": aux["id"]})
        == 0
    )


def test_link_origin_is_persisted_and_not_overwritten_on_repeated_link(client, rows):
    main = upload(client, rows).json()
    aux = upload(client, auxiliary_rows(rows), "1m").json()
    root = f"/api/v1/datasets/{main['id']}/visual-sources"
    client.post(root, json={"dataset_id": aux["id"], "reused": True})
    client.post(root, json={"dataset_id": aux["id"], "reused": False})
    assert client.get(root + f"/{aux['id']}/usage").json()["reused"] is True


def test_old_source_with_larger_coverage_is_identified_as_reused(client, store, rows):
    main, aux, url = pair(client, rows)
    store.db.visual_sources.update_one(
        {"main_id": main["id"], "auxiliary_id": aux["id"]}, {"$unset": {"reused": ""}}
    )
    store.db.datasets.update_one({"id": aux["id"]}, {"$inc": {"first_open_time_ms": -60000}})
    assert client.get(url + "/usage").json()["reused"] is True


def test_shared_source_is_only_unlinked(client, store, rows):
    main, aux, url = pair(client, rows)
    store.db.visual_sources.insert_one({"main_id": "another-main", "auxiliary_id": aux["id"]})
    assert client.get(url + "/usage").json()["shared"] is True
    assert client.delete(url).status_code == 204
    assert store.db.visual_sources.count_documents({"main_id": "another-main"}) == 1
    assert store.db.candles.count_documents({"dataset_id": aux["id"]}) > 0
