"""Validated Market Making replay metadata, without acquiring account executions."""

import copy

import httpx
import pytest

from candlelab.application.market_making_source import MarketMakingProvider
from test_market_making_replay import fixture_data


def configured(settings, monkeypatch, value):
    monkeypatch.setattr(settings, "market_making_mock_rest_url", "http://mm10.local")
    monkeypatch.setattr(settings, "market_making_mock_ws_url", "ws://mm10.local")

    async def get(self, client, url, params=None):
        assert url == "http://mm10.local/v1/mock-info"
        return value

    async def reports(self, url):
        raise AssertionError("Metadata must not open account streams")

    monkeypatch.setattr(MarketMakingProvider, "get", get)
    monkeypatch.setattr(MarketMakingProvider, "reports", reports)


def test_valid_context_does_not_collect_or_publish(client, store, settings, monkeypatch):
    configured(settings, monkeypatch, fixture_data()[0])
    response = client.get("/api/v1/external-sources/market-making/replay-context")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "available": True,
        "synthetic": True,
        "symbol": "BTCUSDT",
        "interval": "1h",
        "fixture": "MARKET_MAKING_10",
        "candle_count": 66,
        "first_open_time_ms": 1768176000000,
        "last_open_time_ms": 1768410000000,
    }
    assert store.db.external_sources.count_documents({}) == 0


def test_missing_configuration(client):
    response = client.get("/api/v1/external-sources/market-making/replay-context")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"


@pytest.mark.parametrize(
    "case",
    [
        "synthetic",
        "symbol",
        "protocol",
        "missing-time",
        "boolean-time",
        "unaligned",
        "hash",
        "order-ids",
        "parameters",
        "not-object",
    ],
)
def test_invalid_manifest_does_not_supply_dates(client, settings, monkeypatch, case):
    value = copy.deepcopy(fixture_data()[0])
    if case == "synthetic":
        value["synthetic"] = False
    if case == "symbol":
        value["symbol"] = "ETHUSDT"
    if case == "protocol":
        value["replay"]["protocol"] = "ARBITRAGE_REPLAY@1"
        value["replay"]["fixture"] = "ARBITRAGE_08"
    if case == "missing-time":
        value["replay"]["open_times_ms"].pop()
    if case == "boolean-time":
        value["replay"]["open_times_ms"][0] = True
    if case == "unaligned":
        value["replay"]["open_times_ms"] = [t + 1 for t in value["replay"]["open_times_ms"]]
    if case == "hash":
        value["replay"]["sha256"] = "bad"
    if case == "order-ids":
        value["order_ids"] = [10, 10]
    if case == "parameters":
        value["parameters"]["fee_rate"] = "0"
    if case == "not-object":
        value = []
    configured(settings, monkeypatch, value)
    response = client.get("/api/v1/external-sources/market-making/replay-context")
    assert response.status_code == 502, response.text
    assert response.json()["error"]["code"] == "MARKET_MAKING_INVALID_REPLAY"


def test_unavailable_provider_is_explicit(client, settings, monkeypatch):
    configured(settings, monkeypatch, fixture_data()[0])

    async def get(self, client, url, params=None):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(MarketMakingProvider, "get", get)
    response = client.get("/api/v1/external-sources/market-making/replay-context")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MARKET_MAKING_PROVIDER_UNAVAILABLE"
