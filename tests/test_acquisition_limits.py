"""Reject oversized acquisition ranges before any request; expose the live limit."""

import pytest
from candlelab.config import Settings
from candlelab.domain.errors import AppError
from candlelab.infrastructure.binance import utc_ms
from candlelab.schemas import BinanceRequest
from test_binance import remote

BODY = {
    "symbol": "BTCUSDT",
    "interval": "1m",
    "startTime": "2026-06-10T00:00:00Z",
    "endTime": "2026-11-23T23:59:00Z",
}


def test_default_capacity_and_instrument_metadata(client, settings):
    assert Settings(_env_file=None).max_candles == 300000
    settings.max_candles = 250000
    result = client.get("/api/v1/instruments").json()
    assert result["acquisition_limits"] == {
        "max_candles": 250000,
        "max_per_request": 1000,
        "interval_ms": {
            "1m": 60000,
            "3m": 180000,
            "5m": 300000,
            "15m": 900000,
            "30m": 1800000,
            "1h": 3600000,
        },
    }


def test_oversized_range_never_calls_binance_or_persists_data(client, store, settings, monkeypatch):
    from candlelab.infrastructure.binance import BinanceClient

    settings.max_candles = 100000

    def unexpected(*args):
        pytest.fail("An oversized range must be rejected before calling Binance")

    monkeypatch.setattr(BinanceClient, "page", unexpected)
    result = client.post("/api/v1/datasets/binance", json=BODY)
    assert result.status_code == 422, result.text
    assert "240.480" in result.text and "100.000" in result.text
    assert store.db.datasets.count_documents({}) == 0


@pytest.mark.parametrize("limit", [1, 500, 1000])
def test_page_size_does_not_change_total_range_validation(settings, limit):
    settings.max_candles = 100000

    def unexpected(*args):
        pytest.fail("No remote page may be requested")

    with pytest.raises(AppError, match="240.480"):
        remote(settings, unexpected).acquire(BinanceRequest(**BODY, limit=limit))


def test_exact_limit_utc_rounding_and_future_open_candles(settings):
    import httpx

    settings.max_candles = 2
    seen = []

    def empty(request):
        seen.append(request)
        return httpx.Response(200, json=[])

    # UTC openings 00:05 and 00:10; 00:15 has not closed at the cutoff.
    request = BinanceRequest(
        symbol="BTCUSDT",
        interval="5m",
        startTime="2026-01-01T00:00:39Z",
        endTime="2026-01-01T01:00:00Z",
    )
    with pytest.raises(AppError, match="Período sem candles fechados"):
        remote(settings, empty, now=utc_ms("2026-01-01T00:15:00Z")).acquire(request)
    assert len(seen) == 1


def test_requested_profile_range_is_allowed_with_new_capacity(settings):
    import httpx

    settings.max_candles = 300000
    seen = []

    def empty(request):
        seen.append(request)
        return httpx.Response(200, json=[])

    with pytest.raises(AppError, match="Período sem candles fechados"):
        remote(settings, empty).acquire(BinanceRequest(**BODY))
    assert len(seen) == 1
