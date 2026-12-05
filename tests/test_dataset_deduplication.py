"""Repeated source acquisitions reuse immutable datasets; overlaps remain distinct."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
from candlelab.domain.candles import parse_candles
from candlelab.infrastructure.binance import BinanceClient
from conftest import upload


def test_repeated_json_reuses_normalized_content_even_with_another_filename(client, store, rows):
    first = upload(client, rows).json()
    normalized = deepcopy(rows)
    for row in normalized:
        for index in (1, 2, 3, 4, 5, 7, 9, 10):
            row[index] = format(Decimal(row[index]), ".10f")
    response = client.post(
        "/api/v1/datasets",
        data={"symbol": "BTCUSDT", "interval": "5m"},
        files={
            "file": (
                "renomeado.json",
                json.dumps(normalized, indent=2).encode(),
                "application/json",
            )
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["id"] == first["id"]
    assert response.json()["content_hash"] == first["content_hash"]
    assert store.db.datasets.count_documents({"status": "published"}) == 1
    assert store.db.candles.count_documents({}) == len(rows)


def test_changed_content_overlapping_periods_and_other_assets_are_not_false_duplicates(
    client, store, rows
):
    first = upload(client, rows).json()
    changed = deepcopy(rows)
    changed[0][7] = str(Decimal(changed[0][7]) + 1)
    second = upload(client, changed).json()
    overlap = upload(client, rows[1:]).json()
    other = upload(client, rows, symbol="ETHUSDT").json()
    assert len({first["id"], second["id"], overlap["id"], other["id"]}) == 4
    assert store.db.datasets.count_documents({"status": "published"}) == 4


def test_same_candles_from_binance_and_json_reuse_the_same_dataset(
    client, store, rows, monkeypatch
):
    first = upload(client, rows).json()
    monkeypatch.setattr(
        BinanceClient,
        "acquire",
        lambda self, request: (parse_candles(rows, "5m", 10000), {"mode": "BINANCE", "query": {}}),
    )
    response = client.post("/api/v1/datasets/binance", json={"symbol": "BTCUSDT", "interval": "5m"})
    assert response.status_code == 200, response.text
    assert response.json()["id"] == first["id"]
    assert store.db.datasets.count_documents({"status": "published"}) == 1
    assert store.db.candles.count_documents({}) == len(rows)


def test_concurrent_publication_never_duplicates_datasets_or_candles(store, settings, rows):
    candles = parse_candles(rows, "5m", 10000)
    instrument = settings.instrument("BTCUSDT", "5m")

    def publish(index):
        return store.publish_dataset(
            candles, instrument, "5m", {"mode": "UPLOAD", "filename": f"source-{index}.json"}
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(publish, range(4)))
    assert len({item["id"] for item in results}) == 1
    assert store.db.datasets.count_documents({"status": "published"}) == 1
    assert store.db.candles.count_documents({}) == len(rows)
