import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from candlelab.api import create_app
from candlelab.infrastructure.external_sources import ExternalProviders
from conftest import upload

FIXTURES = Path(__file__).parent / "fixtures"


def test_scalping_mock_library_and_original_observations(settings, store):
    original = json.loads((FIXTURES / "scalping-data-01.json").read_text())
    candles = json.loads((FIXTURES / "scalping-binance-klines.json").read_text())
    settings.scalping_mock_url = "http://127.0.0.1:3003/v1/scalping"

    def respond(request):
        assert request.url.path == "/v1/scalping"
        return httpx.Response(200, json=original)

    provider = ExternalProviders(settings, httpx.Client(transport=httpx.MockTransport(respond)))
    with TestClient(create_app(settings, store, external=provider)) as api:
        dataset = upload(api, candles, interval="1h").json()
        result = api.post(
            "/api/v1/external-sources/scalping-mock", json={"dataset_id": dataset["id"]}
        )
        assert result.status_code == 200, result.text
        source = result.json()
        assert source["synthetic"] and source["observation_count"] == 66
        assert json.loads(source["snapshot_json"]) == original
        assert api.get("/api/v1/external-sources/" + source["id"]).json() == source
        assert (
            api.post(
                "/api/v1/external-sources/scalping-mock",
                json={"dataset_id": dataset["id"]},
            ).json()["id"]
            == source["id"]
        )
        assert (
            len(api.get("/api/v1/external-sources?indicator_id=SCALPING%401").json()["items"]) == 1
        )
        # Same instrument and interval but missing an opening must not be accepted.
        other = upload(api, candles[:-1], interval="1h").json()
        assert (
            api.post(
                "/api/v1/external-sources/scalping-mock",
                json={"dataset_id": other["id"]},
            ).status_code
            == 422
        )
        assert store.db.external_sources.count_documents({}) == 1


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


def test_scalping_mock_not_configured(client, rows):
    dataset = upload(client, rows).json()
    result = client.post(
        "/api/v1/external-sources/scalping-mock", json={"dataset_id": dataset["id"]}
    )
    assert result.status_code == 503
