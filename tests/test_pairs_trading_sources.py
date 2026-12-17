import asyncio
import copy
import time

import httpx
import pytest

from candlelab.application.pairs_trading_source import PairsTradingProvider, OFFICIAL_REST
from candlelab.domain.errors import AppError
from conftest import upload


def klines(count=3, start=1768176000000, step=3600000):
    return [
        [
            start + i * step,
            "3000.000000000001",
            "3020",
            "2990",
            "3010",
            "1",
            start + (i + 1) * step - 1,
            "3000",
            1,
            "0.5",
            "1500",
            "0",
        ]
        for i in range(count)
    ]


def test_library_accepts_pairs_and_rejects_wrong_primary(client, store):
    body = {
        "indicator_id": "PAIRS_TRADING@1",
        "symbol": "BTCUSDT",
        "currency": "USDT",
        "name": "ETH",
        "source": "test",
        "snapshot_json": '[{"open_time_ms":1768176000000,"eth_price":"3000.000000000001","eth_close":"3010"}]',
    }
    response = client.post("/api/v1/external-sources", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["first_observed_at_ms"] == 1768176000000
    assert (
        client.post("/api/v1/external-sources", json={**body, "symbol": "ETHUSDT"}).status_code
        == 422
    )
    assert store.db.external_sources.count_documents({}) == 1


def test_official_acquires_exact_eth_period_without_mock_configuration(client, store, monkeypatch):
    rows = klines()
    dataset = upload(client, rows, interval="1h").json()
    calls = []

    async def get(self, client, url, params=None):
        calls.append((url, params))
        return rows

    monkeypatch.setattr(PairsTradingProvider, "get", get)
    result = client.post(
        "/api/v1/external-sources/pairs-trading/binance", json={"dataset_id": dataset["id"]}
    )
    assert result.status_code == 200, result.text
    source = result.json()
    assert source["synthetic"] is False
    assert source["observation_count"] == 3
    assert source["provenance"]["auxiliary_symbol"] == "ETHUSDT"
    assert calls == [
        (
            OFFICIAL_REST + "/api/v3/klines",
            {
                "symbol": "ETHUSDT",
                "interval": "1h",
                "startTime": rows[0][0],
                "endTime": rows[-1][0],
                "limit": 1000,
            },
        )
    ]
    assert "3000.000000000001" in source["snapshot_json"]
    assert (
        client.post(
            "/api/v1/external-sources/pairs-trading/binance", json={"dataset_id": dataset["id"]}
        ).json()["id"]
        == source["id"]
    )


@pytest.mark.parametrize(
    "case", ["missing", "duplicate", "out-of-range", "bad-price", "not-closed"]
)
def test_bad_official_candles_do_not_publish(client, store, monkeypatch, case):
    start = (
        (time.time_ns() // 1_000_000 // 3600000) * 3600000
        if case == "not-closed"
        else 1768176000000
    )
    rows = klines(start=start)
    dataset = upload(client, rows, interval="1h").json()
    page = copy.deepcopy(rows)
    if case == "missing":
        page = page[:-1]
    elif case == "duplicate":
        page[1] = copy.deepcopy(page[0])
    elif case == "out-of-range":
        page = klines(4)
    elif case == "bad-price":
        page[0][1] = "NaN"

    async def get(self, client, url, params=None):
        return page if params["startTime"] == rows[0][0] else []

    monkeypatch.setattr(PairsTradingProvider, "get", get)
    response = client.post(
        "/api/v1/external-sources/pairs-trading/binance", json={"dataset_id": dataset["id"]}
    )
    assert response.status_code in (422, 502), response.text
    assert store.db.external_sources.count_documents({}) == 0


def test_wrong_primary_and_missing_mock_configuration(client):
    dataset = upload(client, klines(), interval="1h", symbol="ETHUSDT").json()
    assert (
        client.post(
            "/api/v1/external-sources/pairs-trading/binance", json={"dataset_id": dataset["id"]}
        ).status_code
        == 422
    )
    dataset = upload(client, klines(), interval="1h").json()
    result = client.post(
        "/api/v1/external-sources/pairs-trading/mockoon", json={"dataset_id": dataset["id"]}
    )
    assert result.status_code == 503
    assert result.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"


def test_paginates_eth_candles(settings, store, monkeypatch):
    rows = klines(1001)
    calls = []

    async def get(self, client, url, params=None):
        calls.append(params["startTime"])
        return [r for r in rows if r[0] >= params["startTime"]][:1000]

    monkeypatch.setattr(PairsTradingProvider, "get", get)

    async def run():
        async with httpx.AsyncClient() as client:
            return await PairsTradingProvider(settings, store).candles(
                client, OFFICIAL_REST, "1h", [r[0] for r in rows], official=True
            )

    assert asyncio.run(run()) == rows
    assert calls == [rows[0][0], rows[1000][0]]


@pytest.mark.parametrize(
    "patch", [{"synthetic": False}, {"symbol": "BTCUSDT"}, {"replay": {"fixture": "SCALPING_07"}}]
)
def test_invalid_mock_manifest_is_rejected(settings, store, patch):
    info = {
        "synthetic": True,
        "symbol": "ETHUSDT",
        "replay": {
            "protocol": "PAIRS_TRADING_REPLAY@1",
            "fixture": "PAIRS_TRADING_11",
            "sha256": "0" * 64,
            "open_times_ms": [r[0] for r in klines(66)],
        },
        **patch,
    }
    with pytest.raises(AppError):
        PairsTradingProvider(settings, store).manifest(info)
