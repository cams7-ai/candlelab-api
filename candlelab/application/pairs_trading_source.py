"""Public ETH candle acquisition for the BTC/ETH strategy; no account/trading API."""

import asyncio
import hashlib
import json
import re
import time
from urllib.parse import urlencode, urlparse

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from candlelab.application.external_sources import publish
from candlelab.domain.auxiliary_sources import validate_auxiliary_sources
from candlelab.domain.candles import INTERVALS, parse_candles
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import ExternalSourceRequest

OFFICIAL_REST = "https://data-api.binance.vision"
MAX_BYTES = 8 * 1024 * 1024


def bad(message="Candles de ETH inválidos ou divergentes entre HTTP e WebSocket."):
    return AppError("PAIRS_TRADING_INVALID_RESPONSE", message, status=502)


class PairsTradingProvider:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store

    def endpoints(self, mode):
        if mode == "official":
            return OFFICIAL_REST, None
        rest, ws = (
            self.settings.pairs_trading_mock_rest_url,
            self.settings.pairs_trading_mock_ws_url,
        )
        if (
            not rest
            or not ws
            or urlparse(rest).scheme not in ("http", "https")
            or urlparse(ws).scheme not in ("ws", "wss")
        ):
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_PAIRS_TRADING_MOCK_REST_URL e CANDLELAB_PAIRS_TRADING_MOCK_WS_URL para o Mockoon Pairs Trading 11.",
                status=503,
            )
        return rest.rstrip("/"), ws.rstrip("/")

    async def get(self, client, url, params=None):
        for attempt in range(self.settings.binance_retries + 1):
            try:
                async with client.stream("GET", url, params=params) as response:
                    if response.status_code in (418, 429) or response.status_code >= 500:
                        try:
                            delay = float(response.headers.get("Retry-After", str(2**attempt)))
                        except ValueError:
                            delay = self.settings.max_retry_after + 1
                        if (
                            attempt == self.settings.binance_retries
                            or delay > self.settings.max_retry_after
                        ):
                            raise AppError(
                                "PAIRS_TRADING_PROVIDER_UNAVAILABLE",
                                "Limite ou indisponibilidade da fonte de ETH. Tente novamente mais tarde.",
                                status=503,
                            )
                        await asyncio.sleep(max(0, delay))
                        continue
                    if response.status_code != 200:
                        raise bad("A fonte de ETH rejeitou a consulta.")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_BYTES:
                            raise bad("Resposta do provedor excede 8 MiB.")
                    return json.loads(body)
            except httpx.RequestError:
                if attempt == self.settings.binance_retries:
                    raise AppError(
                        "PAIRS_TRADING_PROVIDER_UNAVAILABLE",
                        "Não foi possível consultar a fonte de ETH.",
                        status=503,
                    ) from None
                await asyncio.sleep(min(2**attempt, self.settings.max_retry_after))
        raise AssertionError("unreachable")

    def manifest(self, info):
        try:
            replay = info["replay"]
            times = replay["open_times_ms"]
            if (
                info["synthetic"] is not True
                or info["symbol"] != "ETHUSDT"
                or replay["protocol"] != "PAIRS_TRADING_REPLAY@1"
                or replay["fixture"] != "PAIRS_TRADING_11"
                or not isinstance(replay["sha256"], str)
                or not re.fullmatch(r"[0-9a-f]{64}", replay["sha256"])
                or not isinstance(times, list)
                or len(times) != 66
                or any(
                    type(t) is not int or not 0 <= t <= 253402300799999 or t % 3600000
                    for t in times
                )
                or any(b - a != 3600000 for a, b in zip(times, times[1:]))
            ):
                raise bad("Manifesto Pairs Trading 11 inválido.")
            return replay
        except (KeyError, TypeError, ValueError):
            raise bad("Manifesto Pairs Trading 11 inválido.") from None

    async def replay_context(self):
        rest, _ = self.endpoints("mock")
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.binance_timeout, follow_redirects=False
            ) as client:
                replay = self.manifest(await self.get(client, rest + "/v1/mock-info"))
            times = replay["open_times_ms"]
            return {
                "available": True,
                "synthetic": True,
                "symbol": "BTCUSDT",
                "auxiliary_symbol": "ETHUSDT",
                "interval": "1h",
                "fixture": "PAIRS_TRADING_11",
                "candle_count": len(times),
                "first_open_time_ms": times[0],
                "last_open_time_ms": times[-1],
            }
        except AppError:
            raise
        except (httpx.HTTPError, OSError, TimeoutError):
            raise AppError(
                "PAIRS_TRADING_PROVIDER_UNAVAILABLE",
                "Não foi possível consultar o período do replay Pairs Trading 11.",
                status=503,
            ) from None
        except (KeyError, TypeError, ValueError):
            raise bad("Manifesto Pairs Trading 11 inválido.") from None

    async def candles(self, client, base, interval, times, *, official):
        following, last = times[0], times[-1]
        duration = INTERVALS[interval]
        result = []
        cutoff = time.time_ns() // 1_000_000
        while following <= last:
            page = await self.get(
                client,
                base + "/api/v3/klines",
                {
                    "symbol": "ETHUSDT",
                    "interval": interval,
                    "startTime": following,
                    "endTime": last,
                    "limit": 1000,
                },
            )
            if not isinstance(page, list) or len(page) > 1000:
                raise bad()
            if not page:
                break
            try:
                parsed = parse_candles(page, interval, 1000)
            except AppError:
                raise bad() from None
            if parsed[0].open_time_ms != following or parsed[-1].open_time_ms > last:
                raise bad("Lacuna, duplicata ou candle fora do período solicitado.")
            if official and any(c.close_time_ms >= cutoff for c in parsed):
                raise AppError(
                    "PAIRS_TRADING_CANDLE_NOT_CLOSED",
                    "A fonte oficial exige candles de ETH já encerrados. Aguarde o fechamento ou escolha um período anterior.",
                    status=422,
                )
            result.extend(page)
            if len(result) > 100000:
                raise bad("Limite de 100000 observações excedido.")
            following = parsed[-1].open_time_ms + duration
        if [row[0] for row in result] != times:
            raise AppError(
                "PAIRS_TRADING_COVERAGE_MISSING",
                "A fonte de ETH deve cobrir exatamente todas as aberturas da sessão, sem lacunas.",
                status=422,
            )
        return result

    async def verify_ws(self, base, replay, rows):
        query = urlencode(
            {
                "replay": replay["fixture"],
                "sha256": replay["sha256"],
                "symbol": "ETHUSDT",
                "interval": "1h",
            }
        )
        async with connect(
            base + "/ws/ethusdt@kline_1h?" + query,
            additional_headers={"Content-Type": "application/json"},
            open_timeout=self.settings.binance_timeout,
            close_timeout=1,
            max_size=MAX_BYTES,
            proxy=None,
        ) as ws:
            for row in rows:
                await ws.send(json.dumps({"open_time_ms": row[0]}))
                event = json.loads(await asyncio.wait_for(ws.recv(), self.settings.binance_timeout))
                k = event["k"]
                if (
                    event["e"] != "kline"
                    or event["s"] != "ETHUSDT"
                    or event["E"] != row[6] + 1
                    or type(k["t"]) is not int
                    or k["t"] != row[0]
                    or type(k["T"]) is not int
                    or k["T"] != row[6]
                    or k["s"] != "ETHUSDT"
                    or k["i"] != "1h"
                    or k["x"] is not True
                    or [k[key] for key in ("o", "h", "l", "c", "v")] != row[1:6]
                    or [k[key] for key in ("q", "n", "V", "Q", "B")] != row[7:12]
                ):
                    raise bad()

    async def acquire(self, dataset, mode):
        if dataset["symbol"] != "BTCUSDT" or dataset["quote_asset"] != "USDT":
            raise AppError(
                "PAIRS_TRADING_DATASET_INCOMPATIBLE",
                "Pairs Trading exige dataset BTCUSDT e usa ETHUSDT como perna auxiliar.",
                status=422,
            )
        if not 1 <= dataset["candle_count"] <= 100000:
            raise AppError(
                "PAIRS_TRADING_TOO_MANY_ROWS", "A fonte aceita até 100000 observações.", status=422
            )
        rest, ws = self.endpoints(mode)
        required = [c.open_time_ms for c in self.store.candles(dataset["id"])]
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.binance_timeout, follow_redirects=False
            ) as client:
                replay = None
                times, interval = required, dataset["interval"]
                if mode == "mock":
                    replay = self.manifest(await self.get(client, rest + "/v1/mock-info"))
                    times, interval = replay["open_times_ms"], "1h"
                    if not required or not set(required).issubset(times):
                        raise AppError(
                            "PAIRS_TRADING_COVERAGE_MISSING",
                            "O replay Pairs Trading 11 não cobre as aberturas desta sessão. Use os candles do tutorial ou importe JSON.",
                            status=422,
                        )
                rows = await self.candles(
                    client, rest, interval, times, official=mode == "official"
                )
                if replay:
                    await self.verify_ws(ws, replay, rows)
                observations = [
                    {"open_time_ms": row[0], "eth_price": row[1], "eth_close": row[4]}
                    for row in rows
                ]
                if (
                    replay
                    and hashlib.sha256(
                        json.dumps(observations, sort_keys=True, separators=(",", ":")).encode()
                    ).hexdigest()
                    != replay["sha256"]
                ):
                    raise bad("As observações de ETH não correspondem ao hash do replay.")
                by_time = {row["open_time_ms"]: row for row in observations}
                raw = json.dumps([by_time[t] for t in required])
                validate_auxiliary_sources(
                    "PAIRS_TRADING@1",
                    {"auxiliary_json": raw},
                    self.store.candles(dataset["id"]),
                    "BTCUSDT",
                )
                source = ExternalSourceRequest(
                    indicator_id="PAIRS_TRADING@1",
                    symbol="BTCUSDT",
                    currency="USDT",
                    name="Demonstração — Mockoon Pairs Trading 11"
                    if replay
                    else f"Binance oficial — ETHUSDT · {interval}",
                    source="MOCK_PAIRS_TRADING@1 — HTTP/WebSocket"
                    if replay
                    else "BINANCE_PAIRS_TRADING@1 — klines ETHUSDT",
                    snapshot_json=raw,
                )
                return publish(
                    self.store,
                    source,
                    {
                        "mode": "MOCKOON_PAIRS_TRADING" if replay else "BINANCE_SPOT_KLINES",
                        "dataset_id": dataset["id"],
                        "primary_symbol": "BTCUSDT",
                        "auxiliary_symbol": "ETHUSDT",
                        "interval": interval,
                        "transports": ["HTTP", "WebSocket"] if replay else ["HTTP"],
                        "replay": replay,
                        "availability": {"eth_price": "candle open", "eth_close": "candle close"},
                    },
                )
        except AppError:
            raise
        except (httpx.HTTPError, WebSocketException, OSError, TimeoutError):
            raise AppError(
                "PAIRS_TRADING_PROVIDER_UNAVAILABLE",
                "Não foi possível consultar a fonte de ETH. Verifique a disponibilidade e as URLs do mock.",
                status=503,
            ) from None
        except (KeyError, TypeError, ValueError, IndexError):
            raise bad() from None
