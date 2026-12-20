"""Shared Momentum Ranking snapshots remain valid in @2 combination leaves."""

import json

import pytest

from candlelab.worker import Worker
from conftest import session, upload
from test_ranking_combinations import definition, observations


@pytest.mark.parametrize("nested", [False, True])
def test_shared_source_survives_confirmation_combination_and_execution(client, store, rows, nested):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    source = client.post(
        "/api/v1/external-sources",
        json={
            "indicator_id": "MOMENTUM_RANKING@2",
            "symbol": "BTCUSDT",
            "currency": "USDT",
            "name": "Universo do exemplo",
            "source": "MOCK_MOMENTUM_RANKING@2 — teste",
            "snapshot_json": json.dumps(observations(rows)),
        },
    )
    assert source.status_code == 200, source.text
    source = source.json()
    payload = definition(json.loads(source["snapshot_json"]), nested)
    leaf = payload["members"][0]["combination"] if nested else payload
    leaf["members"][1]["strategy_id"] = "RANKING_CONFIRMATION@2"
    leaf["members"][1]["auxiliary_filename"] = source["name"]
    saved = client.post("/api/v1/strategy-combinations", json=payload)
    assert saved.status_code == 201, saved.text
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/runs",
        json={"combination_id": saved.json()["id"]},
        headers={"Idempotency-Key": "shared-source"},
    )
    assert response.status_code == 202, response.text
    run = response.json()
    snapshot = json.loads(run["parameters"]["definition_json"])
    leaf = snapshot["members"][0]["combination"] if nested else snapshot
    assert leaf["members"][1]["strategy_id"] == "RANKING_CONFIRMATION@2"
    assert leaf["members"][1]["auxiliary_filename"] == source["name"]
    assert json.loads(leaf["members"][1]["parameters"]["auxiliary_json"]) == json.loads(
        source["snapshot_json"]
    )
    assert Worker(store).once()
    assert store.run(run["id"])["status"] == "completed"
    assert store.db.external_sources.count_documents({}) == 1
