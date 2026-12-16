import asyncio
import json

import pytest

from candlelab.application.arbitrage_collection import ArbitrageCollector, OKX_REST, OKX_WS
from candlelab.application.arbitrage_replay import manifest
from candlelab.application.spot_collection import OFFICIAL_REST, OFFICIAL_WS
from candlelab.config import Settings
from candlelab.domain.arbitrage_observations import observation
from candlelab.domain.errors import AppError
from candlelab.domain.okx_observations import apply_book
from candlelab.domain.spot_observations import SpotState
from conftest import upload


def market(bid="100", ask="101", quantity=".01", received=59000):
    state = SpotState("BTCUSDT", 0)
    quantity = "0.01" if quantity == ".01" else quantity
    state.snapshot(
        {"lastUpdateId": 1, "bids": [[bid, quantity]], "asks": [[ask, quantity]]}, received
    )
    state.ticker(
        {
            "symbol": "BTCUSDT",
            "bidPrice": bid,
            "askPrice": ask,
            "bidQty": quantity,
            "askQty": quantity,
        },
        received,
    )
    return state


def test_two_real_books_capacity_and_causality():
    a = market(quantity="0.02")
    b = market("103", "104", received=59500)
    result = observation([a, b], 60000)
    assert result["row"] == {
        "open_time_ms": 60000,
        "bid": "100",
        "ask": "101",
        "bid_b": "103",
        "ask_b": "104",
        "capacity_base": "0.01",
    }
    b.snapshot({"lastUpdateId": 2, "bids": [["105", "0.2"]], "asks": [["106", "0.2"]]}, 60001)
    assert observation([a, b], 60000) == result
    assert observation([a, b], 63000) is None
    assert observation([market(received=58001), market(received=59999)], 60000) is None
    assert observation([SpotState("BTCUSDT", 0), b], 60000) is None


def okx_book(**changes):
    return {
        "ts": "59500",
        "seqId": 2,
        "bids": [["103", "0.03", "0", "1"]],
        "asks": [["104", "0.01", "0", "1"]],
        **changes,
    }


def test_okx_full_book_is_converted_to_base_capacity():
    state = SpotState("BTCUSDT", 0)
    apply_book(state, okx_book(), 59600)
    assert observation([market(), state], 60000)["row"]["bid_b"] == "103"
    assert state.quotes[-1][3].to_eng_string() == "0.01"
    original = state.quotes[-1]
    apply_book(state, okx_book(seqId=1), 59600)
    assert state.quotes[-1] == original
    apply_book(state, okx_book(ts="59400", seqId=3), 59500)
    assert state.quotes[-1] == original


@pytest.mark.parametrize(
    "changes",
    [
        {"ts": "100"},
        {"ts": "999999999"},
        {"seqId": True},
        {"asks": []},
        {"bids": [["105", "1", "0", "1"]]},
    ],
)
def test_bad_okx_books_are_rejected(changes):
    with pytest.raises(AppError):
        apply_book(SpotState("BTCUSDT", 0), okx_book(**changes), 59600)


def test_official_collection_is_independent_of_mock_configuration(store):
    collector = ArbitrageCollector(Settings(_env_file=None), store)
    assert collector.endpoints("official") == (OFFICIAL_REST, OFFICIAL_WS)
    assert OKX_REST == "https://openapi.okx.com"
    assert OKX_WS == "wss://ws.okx.com/ws/v5/public"
    with pytest.raises(AppError, match="Configure"):
        collector.endpoints("mock")
    assert collector.status("official", "BTCUSDT")["status"] == "IDLE"


@pytest.mark.parametrize("mode", ["official", "mock"])
def test_acquire_exact_coverage_and_provenance(client, store, mode, rows):
    settings = Settings(
        _env_file=None,
        arbitrage_mock_rest_url="http://127.0.0.1:3004",
        arbitrage_mock_ws_url="ws://127.0.0.1:3004",
    )
    collector = ArbitrageCollector(settings, store)
    dataset = upload(client, rows[:3]).json()
    rows = list(store.candles(dataset["id"]))
    with pytest.raises(AppError):
        collector.acquire(dataset, mode)
    for candle in rows:
        collector.save_observation(
            {"mode": mode, "symbol": dataset["symbol"]},
            {
                "row": {
                    "open_time_ms": candle.open_time_ms,
                    "bid": "100",
                    "ask": "101",
                    "bid_b": "103",
                    "ask_b": "104",
                    "capacity_base": "0.01",
                },
                "evidence": {},
            },
            1,
        )
    result = collector.acquire(dataset, mode)
    assert result["synthetic"] is (mode == "mock")
    assert result["provenance"]["markets"] == (
        ["Binance Spot", "OKX Spot"] if mode == "official" else ["A sintético", "B sintético"]
    )
    assert len(json.loads(result["snapshot_json"])) == len(rows)
    assert (
        collector.coverage(dataset, "mock" if mode == "official" else "official")[0]["available"]
        == 0
    )
    assert store.db.spot_observations.count_documents({}) == 0


def test_okx_reader_checks_subscription_instrument(store):
    collector = ArbitrageCollector(Settings(_env_file=None), store)

    class Socket:
        async def recv(self):
            return json.dumps(
                {"arg": {"channel": "books5", "instId": "ETH-USDT"}, "data": [okx_book()]}
            )

    with pytest.raises(AppError, match="Stream"):
        asyncio.run(collector.read_okx(Socket(), "BTC-USDT", asyncio.Queue()))


@pytest.mark.parametrize(
    "patch",
    [
        {"protocol": "SPOT_REPLAY@1"},
        {"fixture": "SCALPING_07"},
        {"sha256": "x"},
        {"open_times_ms": [True] * 66},
    ],
)
def test_invalid_or_scalping_replay_is_rejected(patch):
    info = {
        "synthetic": True,
        "symbol": "BTCUSDT",
        "replay": {
            "protocol": "ARBITRAGE_REPLAY@1",
            "fixture": "ARBITRAGE_08",
            "sha256": "0" * 64,
            "open_times_ms": [1768176000000 + i * 3600000 for i in range(66)],
            **patch,
        },
    }
    with pytest.raises(AppError):
        manifest(info, "BTCUSDT")
