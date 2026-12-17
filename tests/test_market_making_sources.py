import json

import pytest


ROW = {
    "open_time_ms": 1768176000000,
    "bid": "95047.99",
    "ask": "95052.99",
    "maker_buy_filled": False,
    "maker_sell_filled": True,
    "capacity_base": "0.01",
}


def payload(rows):
    return {
        "indicator_id": "MARKET_MAKING@1",
        "symbol": "BTCUSDT",
        "name": "Market Making",
        "source": "Tutorial 10",
        "snapshot_json": json.dumps(rows),
    }


def test_market_making_source_library_roundtrip(client, store):
    response = client.post("/api/v1/external-sources", json=payload([ROW]))
    assert response.status_code == 200, response.text
    source = response.json()
    assert source["indicator_id"] == "MARKET_MAKING@1"
    assert source["observation_count"] == 1
    assert source["first_observed_at_ms"] == ROW["open_time_ms"]
    assert source["currency"] == "USDT"
    assert json.loads(source["snapshot_json"]) == [ROW]
    loaded = client.get("/api/v1/external-sources/" + source["id"])
    assert loaded.status_code == 200
    assert loaded.json()["snapshot_json"] == source["snapshot_json"]
    assert store.db.external_sources.count_documents({}) == 1


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"open_time_ms": 1}],
        [{**ROW, "bid": "99999"}],
        [{**ROW, "maker_buy_filled": "true"}],
        [{**ROW, "maker_sell_filled": 0}],
        [{key: value for key, value in ROW.items() if key != "maker_buy_filled"}],
        [ROW, ROW],
        [{**ROW, "capacity_base": "0"}],
    ],
)
def test_invalid_market_making_source_is_not_saved(client, store, rows):
    response = client.post("/api/v1/external-sources", json=payload(rows))
    assert response.status_code == 422, response.text
    assert store.db.external_sources.count_documents({}) == 0


def test_market_making_source_accepts_no_passive_fills(client):
    rows = [{**ROW, "maker_buy_filled": False, "maker_sell_filled": False}]
    response = client.post("/api/v1/external-sources", json=payload(rows))
    assert response.status_code == 200, response.text
    assert json.loads(response.json()["snapshot_json"]) == rows
