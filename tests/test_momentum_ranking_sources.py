import hashlib
import json
from decimal import Decimal

import pytest

from candlelab.application.momentum_ranking_source import MomentumRankingProvider, OFFICIAL_REST
from candlelab.domain.errors import AppError
from conftest import upload
from test_pairs_trading_sources import klines


def universe(times):
    return [
        {
            "open_time_ms": t,
            "universe": {
                "BTCUSDT": {"roc": "1.234567890123", "liquidity": "2000000"},
                "ETHUSDT": {"roc": "-2", "liquidity": "0"},
            },
        }
        for t in times
    ]


def test_library_normalizes_and_deduplicates(client, store):
    rows = universe([1768176000000, 1768179600000])
    body = {
        "indicator_id": "MOMENTUM_RANKING@2",
        "symbol": "BTCUSDT",
        "currency": "USDT",
        "source": "test",
        "name": "Ranking",
        "snapshot_json": json.dumps(rows),
    }
    a = client.post("/api/v1/external-sources", json=body)
    assert a.status_code == 200, a.text
    b = client.post("/api/v1/external-sources", json=body)
    assert a.json()["id"] == b.json()["id"]
    assert json.loads(a.json()["snapshot_json"]) == rows
    assert store.db.external_sources.count_documents({}) == 1
    assert (
        client.post("/api/v1/external-sources", json={**body, "symbol": "ETHUSDT"}).status_code
        == 422
    )


@pytest.mark.parametrize(
    "bad_universe",
    [
        {},
        {"ETHUSDT": {"roc": "2", "liquidity": "1"}},
        {"BTCUSDT": {"roc": "2", "liquidity": "1"}},
        {"BTCUSDT": {"roc": 2, "liquidity": "1"}, "ETHUSDT": {"roc": "1", "liquidity": "1"}},
        {"BTCUSDT": {"roc": "2", "liquidity": "-1"}, "ETHUSDT": {"roc": "1", "liquidity": "1"}},
        {"BTCUSDT": {"roc": "NaN", "liquidity": "1"}, "ETHUSDT": {"roc": "1", "liquidity": "1"}},
    ],
)
def test_invalid_universe_does_not_publish(client, store, bad_universe):
    response = client.post(
        "/api/v1/external-sources",
        json={
            "indicator_id": "MOMENTUM_RANKING@2",
            "symbol": "BTCUSDT",
            "name": "Bad",
            "source": "test",
            "snapshot_json": json.dumps(
                [{"open_time_ms": 1768176000000, "universe": bad_universe}]
            ),
        },
    )
    assert response.status_code == 422, response.text
    assert store.db.external_sources.count_documents({}) == 0


def history(start, count, step):
    return [
        [
            start + i * step,
            str(100 + i),
            str(100 + i),
            str(100 + i),
            str(100 + i),
            "1",
            start + (i + 1) * step - 1,
            str(i + 1),
            1,
            "0",
            "0",
            "0",
        ]
        for i in range(count)
    ]


def test_official_uses_full_prior_history_and_both_markets(client, store, monkeypatch):
    rows = klines()
    dataset = upload(client, rows, interval="1h").json()
    start = rows[0][0] - 20 * 3600000
    market = history(start, 22, 3600000)
    calls = []

    async def get(self, client, url, params=None):
        calls.append((url, params.copy()))
        return [r for r in market if params["startTime"] <= r[0] <= params["endTime"]][:1000]

    monkeypatch.setattr(MomentumRankingProvider, "get", get)
    result = client.post(
        "/api/v1/external-sources/momentum-ranking/binance", json={"dataset_id": dataset["id"]}
    )
    assert result.status_code == 200, result.text
    source = result.json()
    observations = json.loads(source["snapshot_json"])
    expected = ((Decimal(119) / Decimal(114) - 1) * 100).quantize(Decimal(".000000000001"))
    assert observations[0]["universe"]["BTCUSDT"] == {"roc": str(expected), "liquidity": "210"}
    assert observations[-1]["universe"]["BTCUSDT"]["liquidity"] == "250"
    assert source["synthetic"] is False
    assert source["provenance"]["transports"] == ["HTTP"]
    assert [params["symbol"] for _, params in calls] == ["BTCUSDT", "ETHUSDT"]
    assert all(
        url == OFFICIAL_REST + "/api/v3/klines"
        and p["startTime"] == start
        and p["endTime"] == rows[-1][0] - 3600000
        for url, p in calls
    )
    assert store.db.external_sources.count_documents({}) == 1


@pytest.mark.parametrize("roc_period,liquidity_period", [(2, 3), (8, 3)])
def test_custom_windows_match_request(client, monkeypatch, roc_period, liquidity_period):
    rows = klines()
    dataset = upload(client, rows, interval="1h").json()
    warmup = max(roc_period + 1, liquidity_period)
    start = rows[0][0] - warmup * 3600000
    market = history(start, warmup + 2, 3600000)

    async def get(self, client, url, params=None):
        assert params["startTime"] == start
        return market

    monkeypatch.setattr(MomentumRankingProvider, "get", get)
    response = client.post(
        "/api/v1/external-sources/momentum-ranking/binance",
        json={
            "dataset_id": dataset["id"],
            "roc_period": roc_period,
            "liquidity_period": liquidity_period,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["provenance"]["roc_period"] == roc_period


@pytest.mark.parametrize("issue", ["missing", "duplicate", "gap", "future", "extra"])
def test_bad_official_history_does_not_publish(client, store, monkeypatch, issue):
    rows = klines()
    dataset = upload(client, rows, interval="1h").json()
    market = history(rows[0][0] - 20 * 3600000, 22, 3600000)
    if issue == "missing":
        market.pop()
    if issue == "duplicate":
        market[1] = market[0]
    if issue == "gap":
        market.pop(1)
    if issue == "future":
        import time

        first = (time.time_ns() // 1_000_000 // 3600000) * 3600000
        rows = klines(start=first + 20 * 3600000)
        dataset = upload(client, rows, interval="1h").json()
        market = history(first, 22, 3600000)
    if issue == "extra":
        market = history(market[0][0], 23, 3600000)

    async def get(self, client, url, params=None):
        return market

    monkeypatch.setattr(MomentumRankingProvider, "get", get)
    response = client.post(
        "/api/v1/external-sources/momentum-ranking/binance", json={"dataset_id": dataset["id"]}
    )
    assert response.status_code in (422, 502), response.text
    assert store.db.external_sources.count_documents({}) == 0


def test_missing_mock_configuration_and_request_bounds(client):
    dataset = upload(client, klines(), interval="1h").json()
    assert (
        client.post(
            "/api/v1/external-sources/momentum-ranking/mockoon", json={"dataset_id": dataset["id"]}
        ).status_code
        == 503
    )
    for p in (0, 10001, True):
        assert (
            client.post(
                "/api/v1/external-sources/momentum-ranking/binance",
                json={"dataset_id": dataset["id"], "roc_period": p},
            ).status_code
            == 422
        )


def test_mock_hash_and_universe_are_validated(settings, store):
    rows = universe([1768176000000 + i * 3600000 for i in range(66)])
    replay = {
        "open_times_ms": [r["open_time_ms"] for r in rows],
        "sha256": hashlib.sha256(
            json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
    }
    provider = MomentumRankingProvider(settings, store)
    payload = {"synthetic": True, "symbol": "BTCUSDT", "interval": "1h", "observations": rows}
    assert provider.observations(payload, replay) == rows
    rows[-1]["universe"]["ETHUSDT"]["roc"] = "12"
    with pytest.raises(AppError):
        provider.observations(payload, replay)


def test_pagination_has_exact_boundaries(settings, store, monkeypatch):
    import asyncio
    import httpx

    start = 1768176000000
    rows = history(start, 1001, 60000)
    calls = []

    async def get(self, client, url, params=None):
        calls.append(params["startTime"])
        return [r for r in rows if r[0] >= params["startTime"]][:1000]

    monkeypatch.setattr(MomentumRankingProvider, "get", get)

    async def run():
        async with httpx.AsyncClient() as client:
            return await MomentumRankingProvider(settings, store).candles(
                client, "BTCUSDT", "1m", [r[0] for r in rows]
            )

    assert len(asyncio.run(run())) == 1001
    assert calls == [start, rows[1000][0]]


@pytest.mark.parametrize(
    "patch",
    [{"synthetic": False}, {"universe_symbols": ["BTCUSDT"]}, {"interval": "5m"}, {"replay": {}}],
)
def test_manifest_rejects_wrong_replay(settings, store, patch):
    info = {
        "synthetic": True,
        "symbol": "BTCUSDT",
        "interval": "1h",
        "universe_symbols": ["BTCUSDT", "ETHUSDT"],
        "replay": {
            "protocol": "MOMENTUM_RANKING_REPLAY@1",
            "fixture": "MOMENTUM_RANKING_18",
            "sha256": "0" * 64,
            "open_times_ms": [1768176000000 + i * 3600000 for i in range(66)],
        },
        **patch,
    }
    with pytest.raises(AppError):
        MomentumRankingProvider(settings, store).manifest(info)
