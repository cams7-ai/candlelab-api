import asyncio
import json
from decimal import Decimal

import pytest

from candlelab.application.spot_collection import SpotCollector
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import SpotCollectionRequest
from candlelab.domain.spot_observations import SpotState, METHOD
from candlelab.infrastructure.store import digest
from conftest import upload


def book():
    return {"lastUpdateId": 10, "bids": [["100", "0.02"]], "asks": [["101", "0.01"]]}


def ticker():
    return {
        "symbol": "BTCUSDT",
        "bidPrice": "100",
        "bidQty": "0.02",
        "askPrice": "101",
        "askQty": "0.01",
    }


def trade(i, stamp, sell=False):
    return {
        "a": i,
        "T": stamp,
        "p": "100" if sell else "101",
        "q": "0.004" if sell else "0.006",
        "f": i,
        "l": i,
        "m": sell,
    }


def state():
    s = SpotState("BTCUSDT", 0)
    s.snapshot(book(), 59000)
    s.ticker(ticker(), 59000)
    return s


def test_causal_quote_flow_and_capacity():
    s = state()
    s.trade(trade(1, 10000), 11000)
    s.trade(trade(2, 20000, True), 21000)
    s.trade(trade(3, 59999), 60001)  # arrived after the opening: unavailable
    result = s.observation(60000)
    assert result["row"] == {
        "open_time_ms": 60000,
        "bid": "100",
        "ask": "101",
        "capacity_base": "0.01",
        "flow": "0.2",
    }
    assert result["evidence"]["trade_count"] == 2
    s.depth(
        {
            "e": "depthUpdate",
            "s": "BTCUSDT",
            "E": 60001,
            "U": 11,
            "u": 11,
            "b": [["100", "0"], ["99", "0.01"]],
            "a": [],
        },
        60001,
    )
    assert s.observation(60000) == result  # newer book cannot change a previous opening
    assert max(s.bids) == Decimal("99")


def test_stale_quotes_warmup_and_absence_are_not_filled():
    s = state()
    assert s.observation(59000) is None
    assert s.observation(63000) is None
    assert SpotState("BTCUSDT", 0).observation(60000) is None


def test_depth_sequence_overlap_duplicates_and_gap():
    s = state()
    row = {
        "e": "depthUpdate",
        "s": "BTCUSDT",
        "E": 59100,
        "U": 9,
        "u": 12,
        "b": [["100", "0.05"]],
        "a": [],
    }
    s.depth(row, 59100)
    assert s.last_update_id == 12
    s.depth(row, 59200)
    assert s.bids[Decimal("100")] == Decimal("0.05")
    with pytest.raises(AppError, match="Lacuna"):
        s.depth({**row, "U": 14, "u": 14}, 59300)


@pytest.mark.parametrize(
    "patch",
    [{"m": "false"}, {"q": "0"}, {"q": "NaN"}, {"T": True}, {"T": 999999999}, {"f": 2, "l": 1}],
)
def test_invalid_trades_are_rejected(patch):
    with pytest.raises(AppError):
        state().trade({**trade(1, 50000), **patch}, 59000)


def test_trade_gap_and_deduplication():
    s = state()
    s.trade(trade(1, 50000), 51000)
    s.trade(trade(1, 50000), 52000)
    assert len(s.trades) == 1
    with pytest.raises(AppError, match="Lacuna"):
        s.trade(trade(3, 55000), 56000)


def seed(store, settings, dataset, candles, mode):
    collector = SpotCollector(settings, store)
    provider = digest(collector.endpoints(mode))
    for c in candles:
        stamp = c[0]
        store.db.spot_observations.insert_one(
            {
                "mode": mode,
                "symbol": "BTCUSDT",
                "method": METHOD,
                "provider_id": provider,
                "open_time_ms": stamp,
                "row": {
                    "open_time_ms": stamp,
                    "bid": "100.000000000001",
                    "ask": "101",
                    "flow": "0.2",
                    "capacity_base": "0.01",
                },
                "evidence": {"method": METHOD},
            }
        )
    return collector


def test_api_coverage_source_isolation_and_immutable_snapshot(client, store, settings, rows):
    dataset = upload(client, rows[:3]).json()
    collector = seed(store, settings, dataset, rows[:2], "official")
    endpoint = "/api/v1/external-sources/scalping/spot"
    body = {"dataset_id": dataset["id"], "mode": "official"}
    coverage = client.get("/api/v1/external-sources/scalping/coverage", params=body).json()
    assert coverage["available"] == 2 and coverage["missing"] == 1
    assert client.post(endpoint, json=body).status_code == 422
    assert store.db.external_sources.count_documents({}) == 0
    seed(store, settings, dataset, rows[2:3], "official")
    result = client.post(endpoint, json=body)
    assert result.status_code == 200, result.text
    saved = result.json()
    assert not saved["synthetic"] and saved["source"].startswith("BINANCE_SPOT@1")
    assert len(json.loads(saved["snapshot_json"])) == 3
    assert client.post(endpoint, json=body).json()["id"] == saved["id"]
    settings.scalping_spot_mock_rest_url = "http://mock:3003"
    settings.scalping_spot_mock_ws_url = "ws://mock:3003"
    assert collector.coverage(dataset, "mock")[0]["available"] == 0
    seed(store, settings, dataset, rows[:3], "mock")
    mocked = client.post(endpoint, json={**body, "mode": "mock"}).json()
    assert mocked["synthetic"] and mocked["id"] != saved["id"]
    store.db.spot_observations.delete_many({})
    assert (
        client.get("/api/v1/external-sources/" + saved["id"]).json()["snapshot_json"]
        == saved["snapshot_json"]
    )


def test_collection_fencing_and_shutdown(settings, store):
    async def run():
        collector = SpotCollector(settings, store)

        async def hold(*_):
            await asyncio.sleep(3600)

        collector.session = hold
        request = SpotCollectionRequest(symbol="BTCUSDT", duration_seconds=120)
        first = await collector.start(request)
        assert first["status"] == "RUNNING"
        with pytest.raises(AppError) as error:
            await collector.start(request)
        assert error.value.status == 409
        await asyncio.sleep(0)
        await collector.close()
        assert collector.status("official", "BTCUSDT")["status"] == "STOPPED"

    asyncio.run(run())


def test_configuration_and_period_are_not_silently_changed(client):
    response = client.post(
        "/api/v1/external-sources/scalping/collection", json={"symbol": "BTCUSDT", "mode": "mock"}
    )
    assert response.status_code == 503
    for patch in [{"duration_seconds": 1}, {"symbol": "BAD"}, {"mode": "http://untrusted"}]:
        assert (
            client.post(
                "/api/v1/external-sources/scalping/collection", json={"symbol": "BTCUSDT", **patch}
            ).status_code
            == 422
        )


def test_shutdown_before_task_starts_releases_collection(settings, store):
    async def run():
        collector = SpotCollector(settings, store)
        await collector.start(SpotCollectionRequest(symbol="BTCUSDT", duration_seconds=120))
        await collector.close()
        assert collector.status("official", "BTCUSDT")["status"] == "STOPPED"

    asyncio.run(run())


def test_rest_retry_after_and_rejection_are_bounded(settings, store):
    import httpx

    async def run():
        collector = SpotCollector(settings, store)
        calls = []

        def throttled(request):
            calls.append(request)
            return httpx.Response(429, headers={"Retry-After": "999"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(throttled)) as client:
            with pytest.raises(AppError) as failure:
                await collector.rest(client, "https://provider.invalid", "/api/v3/depth")
            assert failure.value.status == 503
        assert len(calls) == 1

    asyncio.run(run())
