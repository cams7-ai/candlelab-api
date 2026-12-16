import json

import pytest


@pytest.mark.parametrize(
    "payload",
    [
        [],
        [{"open_time_ms": 1}],
        [
            {
                "open_time_ms": 1,
                "bid": "101",
                "ask": "100",
                "flow": "0.2",
                "capacity_base": "1",
            }
        ],
    ],
)
def test_bad_scalping_import_does_not_publish(client, store, payload):
    result = client.post(
        "/api/v1/external-sources",
        json={
            "indicator_id": "SCALPING@1",
            "symbol": "BTCUSDT",
            "name": "upload",
            "source": "test",
            "snapshot_json": json.dumps(payload),
        },
    )
    assert result.status_code == 422, result.text
    assert store.db.external_sources.count_documents({}) == 0
