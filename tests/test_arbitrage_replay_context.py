"""Read-only replay metadata drives the independent configuration form."""

import copy

import pytest

from candlelab.application.arbitrage_collection import ArbitrageCollector


def info():
    return {
        "synthetic": True,
        "symbol": "BTCUSDT",
        "replay": {
            "protocol": "ARBITRAGE_REPLAY@1",
            "fixture": "ARBITRAGE_08",
            "sha256": "a" * 64,
            "open_times_ms": [1768176000000 + i * 3600000 for i in range(66)],
        },
    }


def configured(settings, monkeypatch, value):
    monkeypatch.setattr(settings, "arbitrage_mock_rest_url", "http://replay.local")
    monkeypatch.setattr(settings, "arbitrage_mock_ws_url", "ws://replay.local")

    async def rest(self, client, base, path, params=None):
        assert base == "http://replay.local"
        assert path == "/v1/mock-info"
        return value

    monkeypatch.setattr(ArbitrageCollector, "rest", rest)


def test_context_comes_from_validated_manifest_without_collecting(
    client, settings, store, monkeypatch
):
    configured(settings, monkeypatch, info())
    result = client.get("/api/v1/external-sources/arbitrage/replay-context")
    assert result.status_code == 200, result.text
    assert result.json() == {
        "available": True,
        "synthetic": True,
        "symbol": "BTCUSDT",
        "interval": "1h",
        "fixture": "ARBITRAGE_08",
        "candle_count": 66,
        "first_open_time_ms": 1768176000000,
        "last_open_time_ms": 1768410000000,
    }
    assert store.db.external_sources.count_documents({}) == 0
    assert store.db.arbitrage_collections.count_documents({}) == 0
    assert store.db.arbitrage_observations.count_documents({}) == 0


def test_missing_configuration_is_explicit(client):
    response = client.get("/api/v1/external-sources/arbitrage/replay-context")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"


def test_live_mock_has_no_historical_context(client, settings, monkeypatch):
    configured(settings, monkeypatch, {"synthetic": True, "symbol": "BTCUSDT"})
    response = client.get("/api/v1/external-sources/arbitrage/replay-context")
    assert response.status_code == 200
    assert response.json() == {"available": False, "reason": "LIVE_MOCK"}


@pytest.mark.parametrize(
    "case",
    [
        "not-synthetic",
        "wrong-symbol",
        "bad-protocol",
        "missing-time",
        "bad-time",
        "bad-hash",
        "not-object",
    ],
)
def test_invalid_manifest_does_not_supply_context(client, settings, store, monkeypatch, case):
    value = copy.deepcopy(info())
    if case == "not-synthetic":
        value["synthetic"] = False
    if case == "wrong-symbol":
        value["symbol"] = "ETHUSDT"
    if case == "bad-protocol":
        value["replay"]["protocol"] = "OTHER@1"
    if case == "missing-time":
        value["replay"]["open_times_ms"].pop()
    if case == "bad-time":
        value["replay"]["open_times_ms"][0] = True
    if case == "bad-hash":
        value["replay"]["sha256"] = "invalid"
    if case == "not-object":
        value = []
    configured(settings, monkeypatch, value)
    response = client.get("/api/v1/external-sources/arbitrage/replay-context")
    assert response.status_code == 502, response.text
    assert store.db.arbitrage_observations.count_documents({}) == 0


def test_scalping_protocol_is_not_an_arbitrage_replay(client, settings, monkeypatch):
    value = info()
    value["replay"]["protocol"] = "SPOT_REPLAY@1"
    value["replay"]["fixture"] = "SCALPING_07"
    configured(settings, monkeypatch, value)
    response = client.get("/api/v1/external-sources/arbitrage/replay-context")
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "ARBITRAGE_INVALID_REPLAY"
