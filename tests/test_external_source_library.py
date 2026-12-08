import json

import httpx
import pytest
from fastapi.testclient import TestClient

from candlelab.api import create_app
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import OpenInterestAcquisition
from candlelab.infrastructure.external_sources import ExternalProviders
from conftest import upload


def source(**extra):
    return {
        "indicator_id": "OPEN_INTEREST@1",
        "symbol": "BTCUSDT",
        "name": "OI fixture",
        "source": "USD-M fixture",
        "snapshot_json": json.dumps(
            [{"observed_at_ms": 1000, "quantity": "10", "value_usdt": "700000"}]
        ),
        **extra,
    }


def test_publish_deduplicate_reopen_and_page(client, store, settings):
    payload = source()
    first = client.post("/api/v1/external-sources", json=payload)
    assert first.status_code == 200, first.text
    saved = first.json()
    payload["snapshot_json"] = json.dumps(
        json.loads(payload["snapshot_json"]), indent=4, sort_keys=True
    )
    assert client.post("/api/v1/external-sources", json=payload).json()["id"] == saved["id"]
    assert store.db.external_sources.count_documents({}) == 1
    with TestClient(create_app(settings, store)) as reopened:
        summary = reopened.get("/api/v1/external-sources?symbol=BTCUSDT&limit=1").json()["items"][0]
        assert "snapshot_json" not in summary
        assert summary["observation_count"] == 1
        assert (
            reopened.get("/api/v1/external-sources/" + saved["id"]).json()["snapshot_json"]
            == saved["snapshot_json"]
        )
        assert not reopened.get("/api/v1/external-sources?symbol=ETHUSDT").json()["items"]
        assert reopened.get("/api/v1/external-sources/missing").status_code == 404
    for i in (2000, 3000):
        raw = [{"observed_at_ms": i, "quantity": "20", "value_usdt": "30"}]
        assert (
            client.post(
                "/api/v1/external-sources", json=source(snapshot_json=json.dumps(raw))
            ).status_code
            == 200
        )
    page = client.get("/api/v1/external-sources?limit=1").json()
    following = client.get(
        "/api/v1/external-sources", params={"limit": 1, "cursor": page["next_cursor"]}
    ).json()
    assert following["items"][0]["id"] != page["items"][0]["id"]


@pytest.mark.parametrize(
    "patch",
    [
        {"snapshot_json": "[]"},
        {"snapshot_json": "bad"},
        {"source": " "},
        {"currency": "USD"},
        {"snapshot_json": '[{"observed_at_ms":true,"quantity":"1","value_usdt":"1"}]'},
    ],
)
def test_invalid_external_import_is_not_persisted(client, store, patch):
    assert client.post("/api/v1/external-sources", json=source(**patch)).status_code == 422
    assert store.db.external_sources.count_documents({}) == 0


def test_mockoon_acquisition_is_explicitly_synthetic(settings, store, rows):
    def respond(request):
        assert request.url.path == "/consensus"
        q = request.url.params
        return httpx.Response(
            200,
            json=[
                {
                    "published_at_ms": int(q["published_at_ms"]),
                    "horizon_end_ms": int(q["horizon_end_ms"]),
                    "symbol": q["symbol"],
                    "currency": q["currency"],
                    "low": "60000",
                    "mean": "70000",
                    "high": "80000",
                    "analyst_count": 3,
                    "provider": "example",
                    "source_url": "https://example.invalid/mock",
                }
            ],
        )

    settings.analyst_mock_url = "http://127.0.0.1:3001/consensus"
    provider = ExternalProviders(settings, httpx.Client(transport=httpx.MockTransport(respond)))
    with TestClient(create_app(settings, store, external=provider)) as api:
        dataset = upload(api, rows).json()
        response = api.post(
            "/api/v1/external-sources/analyst-mock", json={"dataset_id": dataset["id"]}
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["synthetic"] and result["source"].startswith("MOCK_PRICE_TARGET@1")
        assert json.loads(result["snapshot_json"])[0]["provider"].startswith("MOCK")


def test_oi_provider_pagination_retry_and_retention(settings):
    cutoff = 2_000_000_000_000
    start = cutoff - 1000
    calls = []

    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        first = int(request.url.params["startTime"])
        count = 500 if first == start else 1
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": "BTCUSDT",
                    "timestamp": first + i,
                    "sumOpenInterest": "10",
                    "sumOpenInterestValue": "700000",
                }
                for i in range(count)
            ],
        )

    provider = ExternalProviders(
        settings,
        httpx.Client(transport=httpx.MockTransport(respond)),
        sleep=lambda _: None,
        now=lambda: cutoff,
    )
    request = OpenInterestAcquisition(symbol="BTCUSDT", start_time_ms=start, end_time_ms=cutoff)
    result = provider.open_interest(request)
    assert len(json.loads(result.snapshot_json)) == 501
    assert len(calls) == 3
    with pytest.raises(AppError, match="30 dias"):
        provider.open_interest(request.model_copy(update={"start_time_ms": 0}))
    assert len(calls) == 3


def test_oi_empty_or_malformed_response(settings):
    request = OpenInterestAcquisition(symbol="BTCUSDT", start_time_ms=1000, end_time_ms=2000)
    for payload in ([], [{"symbol": "ETHUSDT"}]):
        provider = ExternalProviders(
            settings,
            httpx.Client(
                transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
            ),
            now=lambda: 2000,
        )
        with pytest.raises((AppError, ValueError)):
            provider.open_interest(request)


def test_provider_errors_preserve_library(settings, store, rows):
    from candlelab.domain.external_sources import ExternalSourceRequest
    from candlelab.application.external_sources import publish

    original = publish(store, ExternalSourceRequest(**source()))
    settings.analyst_mock_url = "http://127.0.0.1:3001/consensus"
    provider = ExternalProviders(
        settings, httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    )
    with TestClient(create_app(settings, store, external=provider)) as api:
        dataset = upload(api, rows).json()
        response = api.post(
            "/api/v1/external-sources/analyst-mock", json={"dataset_id": dataset["id"]}
        )
        assert response.status_code == 502
        assert api.get("/api/v1/external-sources/" + original["id"]).status_code == 200
        assert store.db.external_sources.count_documents({}) == 1


def test_open_interest_mockoon_is_synthetic_and_reusable(settings, store, rows):
    seen = []

    def respond(request):
        seen.append(request)
        q = request.url.params
        assert q["symbol"] == "BTCUSDT"
        assert q["interval_ms"] == "300000"
        return httpx.Response(
            200,
            json=[
                {
                    "observed_at_ms": int(q["start_time_ms"]) + i * int(q["interval_ms"]),
                    "quantity": str(12500 + i % 4 * 25),
                    "value_usdt": str((12500 + i % 4 * 25) * 70000),
                }
                for i in range(int(q["count"]))
            ],
        )

    settings.open_interest_mock_url = "http://127.0.0.1:3002/v1/open-interest"
    provider = ExternalProviders(settings, httpx.Client(transport=httpx.MockTransport(respond)))
    with TestClient(create_app(settings, store, external=provider)) as api:
        dataset = upload(api, rows).json()
        response = api.post(
            "/api/v1/external-sources/open-interest/mockoon", json={"dataset_id": dataset["id"]}
        )
        assert response.status_code == 200, response.text
        saved = response.json()
        assert saved["synthetic"]
        assert saved["source"].startswith("MOCK_OPEN_INTEREST@1")
        assert saved["observation_count"] == len(rows)
        repeated = api.post(
            "/api/v1/external-sources/open-interest/mockoon", json={"dataset_id": dataset["id"]}
        ).json()
        assert repeated["id"] == saved["id"]
        assert store.db.external_sources.count_documents({}) == 1
        from conftest import session
        from candlelab.worker import Worker

        sess = session(api, dataset["id"]).json()
        run = api.post(
            f"/api/v1/sessions/{sess['id']}/analyses",
            json={
                "indicators": [
                    {
                        "key": "oi",
                        "indicator_id": "OPEN_INTEREST@1",
                        "parameters": {
                            "source": saved["source"],
                            "contract_symbol": "BTCUSDT",
                            "snapshot_json": saved["snapshot_json"],
                        },
                    }
                ]
            },
        ).json()
        assert Worker(store).once()
        completed = api.get("/api/v1/runs/" + run["id"]).json()
        assert completed["status"] == "completed", completed
        assert "MOCK_OPEN_INTEREST:oi" in completed["diagnostics"]
    assert len(seen) == 2


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"wrong": "shape"},
        [{"observed_at_ms": 0, "quantity": "10", "value_usdt": "1"}],
        [{"observed_at_ms": 1000, "quantity": "-1", "value_usdt": "1"}],
    ],
)
def test_open_interest_mockoon_rejects_invalid_data(settings, store, rows, payload):
    settings.open_interest_mock_url = "http://127.0.0.1:3002/v1/open-interest"
    provider = ExternalProviders(
        settings,
        httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload))),
    )
    with TestClient(create_app(settings, store, external=provider)) as api:
        dataset = upload(api, rows).json()
        response = api.post(
            "/api/v1/external-sources/open-interest/mockoon", json={"dataset_id": dataset["id"]}
        )
        assert response.status_code == 502
        assert store.db.external_sources.count_documents({}) == 0


def test_open_interest_mockoon_missing_config_and_failure(settings, store, rows):
    with TestClient(create_app(settings, store)) as api:
        dataset = upload(api, rows).json()
        response = api.post(
            "/api/v1/external-sources/open-interest/mockoon", json={"dataset_id": dataset["id"]}
        )
        assert response.status_code == 503
        assert "CANDLELAB_OPEN_INTEREST_MOCK_URL" in response.text
    settings.open_interest_mock_url = "http://127.0.0.1:3002/v1/open-interest"
    provider = ExternalProviders(
        settings, httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    )
    with TestClient(create_app(settings, store, external=provider)) as api:
        response = api.post(
            "/api/v1/external-sources/open-interest/mockoon", json={"dataset_id": dataset["id"]}
        )
        assert response.status_code == 502
        assert store.db.external_sources.count_documents({}) == 0
