import asyncio
import json

import httpx
import pytest

from candlelab.api import create_app
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import OpenInterestAcquisition
from candlelab.infrastructure.external_sources import ExternalProviders, OI_URL


def request(**patch):
    return OpenInterestAcquisition(
        symbol="BTCUSDT", period="1h", start_time_ms=1000, end_time_ms=2000, **patch
    )


def test_replay_is_explicit_and_paginates_without_online_retention(settings):
    settings.open_interest_replay_url = "http://127.0.0.1:3002/futures/data/openInterestHist"
    calls = []

    def respond(req):
        calls.append(req)
        first = int(req.url.params["startTime"])
        assert str(req.url).startswith(settings.open_interest_replay_url)
        assert req.url.params["period"] == "1h"
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": "BTCUSDT",
                    "timestamp": first + i,
                    "sumOpenInterest": "10",
                    "sumOpenInterestValue": "700000",
                }
                for i in range(500 if first == 1000 else 1)
            ],
        )

    provider = ExternalProviders(
        settings,
        httpx.Client(transport=httpx.MockTransport(respond)),
        now=lambda: 9_000_000_000_000,
    )
    result = provider.open_interest(request(mode="replay"))
    assert len(calls) == 2
    assert len(json.loads(result.snapshot_json)) == 501
    assert result.source.startswith("MOCK_OPEN_INTEREST@1")
    assert "reprodução histórica" in result.source
    with pytest.raises(AppError, match="30 dias"):
        provider.open_interest(request())
    assert len(calls) == 2


def test_official_never_redirects_to_replay(settings):
    settings.open_interest_replay_url = "http://127.0.0.1:3002/futures/data/openInterestHist"
    calls = []

    def respond(req):
        calls.append(req)
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": "BTCUSDT",
                    "timestamp": 1000,
                    "sumOpenInterest": "10",
                    "sumOpenInterestValue": "20",
                }
            ],
        )

    result = ExternalProviders(
        settings, httpx.Client(transport=httpx.MockTransport(respond)), now=lambda: 2000
    ).open_interest(request())
    assert str(calls[0].url).startswith(OI_URL)
    assert not result.source.startswith("MOCK")


def test_replay_config_contract_and_failure(settings):
    provider = ExternalProviders(
        settings,
        httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503))),
        sleep=lambda _: None,
    )
    with pytest.raises(AppError, match="CANDLELAB_OPEN_INTEREST_REPLAY_URL"):
        provider.open_interest(request(mode="replay"))
    settings.open_interest_replay_url = "http://127.0.0.1:3002/futures/data/openInterestHist"
    with pytest.raises(AppError, match="somente BTCUSDT"):
        provider.open_interest(request(mode="replay").model_copy(update={"period": "5m"}))
    with pytest.raises(AppError, match="fonte de demonstração"):
        provider.open_interest(request(mode="replay"))


def test_replay_endpoint_persists_provenance_and_snapshot(settings, store):
    settings.open_interest_replay_url = "http://127.0.0.1:3002/futures/data/openInterestHist"
    provider = ExternalProviders(
        settings,
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200,
                    json=[
                        {
                            "symbol": "BTCUSDT",
                            "timestamp": 1000,
                            "sumOpenInterest": "10",
                            "sumOpenInterestValue": "20",
                        }
                    ],
                )
            )
        ),
        now=lambda: 9_000_000_000_000,
    )
    app = create_app(settings, store, external=provider)

    async def acquire():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/api/v1/external-sources/open-interest/binance",
                json=request(mode="replay").model_dump(),
            )

    response = asyncio.run(acquire())
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["synthetic"] is True
    assert result["provenance"]["mode"] == "BINANCE_FUTURES_REPLAY"
    assert result["provenance"]["data_kind"] == "historical_replay"
    assert json.loads(result["snapshot_json"])[0]["quantity"] == "10"
    assert store.db.external_sources.count_documents({}) == 1
