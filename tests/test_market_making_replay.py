import copy
import hashlib
import json

import pytest

from candlelab.application.market_making_source import MarketMakingProvider
from candlelab.domain.errors import AppError
from candlelab.domain.market_making_replay import reconstruct
from conftest import upload


def fixture_data():
    times = [1768176000000 + i * 3600000 for i in range(66)]
    quotes = [
        {"symbol": "BTCUSDT", "bidPrice": "100", "askPrice": "101", "bidQty": "1", "askQty": "1"}
        for _ in times
    ]
    rows = [
        {
            "open_time_ms": t,
            "bid": "100",
            "ask": "101",
            "capacity_base": "1",
            "maker_buy_filled": i == 1,
            "maker_sell_filled": i == 2,
        }
        for i, t in enumerate(times)
    ]
    trades, reports = [], []
    for i, (price, commission) in enumerate([("100", "0.100"), ("101", "0.101")]):
        trade = {
            "symbol": "BTCUSDT",
            "id": i + 1,
            "orderId": i + 10,
            "price": price,
            "qty": "1",
            "quoteQty": price,
            "commission": commission,
            "commissionAsset": "USDT",
            "time": times[i + 1],
            "isMaker": True,
            "isBuyer": i == 0,
        }
        event = {
            "e": "executionReport",
            "x": "TRADE",
            "X": "FILLED",
            "m": True,
            "s": "BTCUSDT",
            "S": "BUY" if i == 0 else "SELL",
            "i": trade["orderId"],
            "t": trade["id"],
            "T": trade["time"],
            "L": price,
            "l": "1",
            "n": commission,
            "N": "USDT",
            "p": price,
            "q": "1",
            "z": "1",
            "Z": price,
        }
        trades.append(trade)
        reports.append({"subscriptionId": 0, "event": event})
    info = {
        "synthetic": True,
        "symbol": "BTCUSDT",
        "order_ids": [10, 11],
        "parameters": {
            "initial_cash": "1000",
            "fee_rate": "0.001",
            "quantity_step": "0.000001",
            "stop_pct": "3",
        },
        "replay": {
            "protocol": "MARKET_MAKING_ACCOUNT_REPLAY@1",
            "fixture": "MARKET_MAKING_10",
            "sha256": hashlib.sha256(
                json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "open_times_ms": times,
        },
    }
    return info, quotes, trades, reports, rows


def test_reconstructs_fills_from_matching_transports():
    info, quotes, trades, reports, rows = fixture_data()
    assert reconstruct(info, quotes, trades, reports) == rows
    assert reconstruct(info, quotes, trades, list(reversed(reports))) == rows


@pytest.mark.parametrize(
    "case",
    [
        "hash",
        "manifest",
        "maker",
        "side",
        "duplicate",
        "timestamp",
        "quote",
        "price",
        "quantity",
        "commission",
        "ws-price",
        "ws-order",
        "missing-quote",
    ],
)
def test_inconsistent_replay_is_rejected(case):
    info, quotes, trades, reports, _ = fixture_data()
    if case == "hash":
        info["replay"]["sha256"] = "0" * 64
    elif case == "manifest":
        info["synthetic"] = False
    elif case == "maker":
        trades[0]["isMaker"] = False
    elif case == "side":
        trades[0]["isBuyer"] = "true"
    elif case == "duplicate":
        reports[1] = copy.deepcopy(reports[0])
    elif case == "timestamp":
        trades[0]["time"] += 1
    elif case == "quote":
        quotes[0]["bidPrice"] = "102"
    elif case == "price":
        trades[0]["price"] = "99"
    elif case == "quantity":
        trades[0]["qty"] = "2"
    elif case == "commission":
        trades[0]["commission"] = "0"
    elif case == "ws-price":
        reports[0]["event"]["L"] = "99"
    elif case == "ws-order":
        reports[0]["event"]["i"] = 123
    elif case == "missing-quote":
        quotes.pop()
    with pytest.raises(AppError):
        reconstruct(info, quotes, trades, reports)


def test_api_reports_missing_configuration_without_publishing(client, store, rows):
    dataset = upload(client, rows[:3]).json()
    response = client.post(
        "/api/v1/external-sources/market-making/mockoon", json={"dataset_id": dataset["id"]}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"
    assert store.db.external_sources.count_documents({}) == 0


def test_acquisition_validates_both_transports_before_publish(
    client, store, rows, settings, monkeypatch
):
    info, quotes, trades, reports, reference = fixture_data()
    settings.market_making_mock_rest_url = "http://mockoon:3005"
    settings.market_making_mock_ws_url = "ws://mockoon:3005"
    data = copy.deepcopy(rows[:3])
    for i, row in enumerate(data):
        row[0] = info["replay"]["open_times_ms"][i]
        row[6] = row[0] + 3600000 - 1
    dataset = upload(client, data, interval="1h").json()
    calls = []

    async def get(self, client, url, params=None):
        calls.append(url)
        if url.endswith("/v1/mock-info"):
            return info
        if url.endswith("/api/v3/myTrades"):
            return trades
        return quotes[info["replay"]["open_times_ms"].index(params["openTime"])]

    async def websocket(self, url):
        calls.append(url + "/ws/market-making-10")
        return reports

    monkeypatch.setattr(MarketMakingProvider, "get", get)
    monkeypatch.setattr(MarketMakingProvider, "reports", websocket)
    body = {"dataset_id": dataset["id"]}
    response = client.post("/api/v1/external-sources/market-making/mockoon", json=body)
    assert response.status_code == 200, response.text
    source = response.json()
    assert source["synthetic"] is True
    assert json.loads(source["snapshot_json"]) == reference[:3]
    assert any("/api/v3/myTrades" in c for c in calls)
    assert any("/api/v3/ticker/bookTicker" in c for c in calls)
    assert any("/ws/market-making-10" in c for c in calls)
    store.db.external_sources.delete_many({})
    reports[0]["event"]["L"] = "99"
    response = client.post("/api/v1/external-sources/market-making/mockoon", json=body)
    assert response.status_code == 502, response.text
    assert store.db.external_sources.count_documents({}) == 0
