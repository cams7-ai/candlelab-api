"""Validated Machine Learning replay metadata without candle acquisition or publication."""

import copy

import httpx
import pytest

from candlelab.application.machine_learning_source import MachineLearningProvider


def manifest():
    return {
        "synthetic": True,
        "symbol": "BTCUSDT",
        "interval": "1h",
        "model_kind": "synthetic-not-trained",
        "replay": {
            "protocol": "ML_PREDICTIONS_REPLAY@1",
            "fixture": "MACHINE_LEARNING_12",
            "sha256": "a" * 64,
            "open_times_ms": [1768176000000 + i * 3600000 for i in range(66)],
        },
    }


def configured(settings, monkeypatch, value):
    monkeypatch.setattr(settings, "machine_learning_mock_rest_url", "http://ml12.local")
    monkeypatch.setattr(settings, "machine_learning_mock_ws_url", "ws://ml12.local")

    async def get(self, client, url, params=None):
        assert url == "http://ml12.local/v1/mock-info"
        return value

    async def verify_ws(self, *args):
        raise AssertionError("Metadata must not open WebSocket")

    def predictions(self, *args, **kwargs):
        raise AssertionError("Metadata must not acquire predictions")

    monkeypatch.setattr(MachineLearningProvider, "get", get)
    monkeypatch.setattr(MachineLearningProvider, "verify_ws", verify_ws)
    monkeypatch.setattr(MachineLearningProvider, "predictions", predictions)


def test_valid_context_does_not_collect_or_publish(client, store, settings, monkeypatch):
    configured(settings, monkeypatch, manifest())
    response = client.get("/api/v1/external-sources/machine-learning/replay-context")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "available": True,
        "synthetic": True,
        "symbol": "BTCUSDT",
        "interval": "1h",
        "fixture": "MACHINE_LEARNING_12",
        "candle_count": 66,
        "first_open_time_ms": 1768176000000,
        "last_open_time_ms": 1768410000000,
    }
    assert store.db.external_sources.count_documents({}) == 0


def test_missing_configuration(client):
    response = client.get("/api/v1/external-sources/machine-learning/replay-context")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"


@pytest.mark.parametrize(
    "case",
    [
        "synthetic",
        "interval",
        "model-kind",
        "symbol",
        "protocol",
        "missing-time",
        "boolean-time",
        "unaligned",
        "hash",
        "fixture",
        "gap",
        "not-object",
    ],
)
def test_invalid_manifest_does_not_supply_dates(client, settings, monkeypatch, case):
    value = copy.deepcopy(manifest())
    if case == "synthetic":
        value["synthetic"] = False
    if case == "interval":
        value["interval"] = "5m"
    if case == "model-kind":
        value["model_kind"] = "trained"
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
    if case == "fixture":
        value["replay"]["fixture"] = "MARKET_MAKING_10"
    if case == "gap":
        value["replay"]["open_times_ms"][-1] += 3600000
    if case == "not-object":
        value = []
    configured(settings, monkeypatch, value)
    response = client.get("/api/v1/external-sources/machine-learning/replay-context")
    assert response.status_code == 502, response.text
    assert response.json()["error"]["code"] == "MACHINE_LEARNING_INVALID_RESPONSE"


def test_unavailable_provider_is_explicit(client, settings, monkeypatch):
    configured(settings, monkeypatch, manifest())

    async def get(self, client, url, params=None):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(MachineLearningProvider, "get", get)
    response = client.get("/api/v1/external-sources/machine-learning/replay-context")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "MACHINE_LEARNING_PROVIDER_UNAVAILABLE"
