"""Historical BTC/ETH ranking snapshots and deterministic tutorial 18 replay."""

import asyncio
import hashlib
import json
import re
import time
from decimal import Decimal, localcontext
from urllib.parse import urlencode, urlparse

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from candlelab.application.external_sources import publish
from candlelab.domain.auxiliary_sources import validate_auxiliary_sources
from candlelab.domain.candles import INTERVALS, parse_candles
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import ExternalSourceRequest
from candlelab.domain.numbers import INDICATOR_CONTEXT, wire
from candlelab.domain.tutorial_data import rows_from_json

OFFICIAL_REST = "https://data-api.binance.vision"
SYMBOLS = ("BTCUSDT", "ETHUSDT")
MAX_BYTES = 8 * 1024 * 1024


def bad(message="Universo de ranking inválido ou divergente entre HTTP e WebSocket."):
    return AppError("MOMENTUM_RANKING_INVALID_RESPONSE", message, status=502)


class MomentumRankingProvider:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store

    def endpoints(self, mode):
        if mode == "official":
            return OFFICIAL_REST, None
        rest, ws = (
            self.settings.momentum_ranking_mock_rest_url,
            self.settings.momentum_ranking_mock_ws_url,
        )
        if (
            not rest
            or not ws
            or urlparse(rest).scheme not in ("http", "https")
            or urlparse(ws).scheme not in ("ws", "wss")
        ):
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_MOMENTUM_RANKING_MOCK_REST_URL e CANDLELAB_MOMENTUM_RANKING_MOCK_WS_URL para o exemplo 18.",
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
                            or not 0 <= delay <= self.settings.max_retry_after
                        ):
                            raise AppError(
                                "MOMENTUM_RANKING_PROVIDER_UNAVAILABLE",
                                "Limite ou indisponibilidade do provedor de ranking.",
                                status=503,
                            )
                        await asyncio.sleep(delay)
                        continue
                    if response.status_code != 200:
                        raise bad("O provedor rejeitou a consulta do universo.")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_BYTES:
                            raise bad("Resposta do provedor excede 8 MiB.")
                    return json.loads(body)
            except httpx.RequestError:
                if attempt == self.settings.binance_retries:
                    raise AppError(
                        "MOMENTUM_RANKING_PROVIDER_UNAVAILABLE",
                        "Não foi possível consultar o provedor de ranking.",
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
                or info["symbol"] != "BTCUSDT"
                or info["interval"] != "1h"
                or info["universe_symbols"] != list(SYMBOLS)
                or replay["protocol"] != "MOMENTUM_RANKING_REPLAY@1"
                or replay["fixture"] != "MOMENTUM_RANKING_18"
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
                raise bad("Manifesto Momentum Ranking 18 inválido.")
            return replay
        except (KeyError, TypeError, ValueError):
            raise bad("Manifesto Momentum Ranking 18 inválido.") from None

    def observations(self, payload, replay):
        try:
            rows = payload["observations"]
            if (
                payload["synthetic"] is not True
                or payload["symbol"] != "BTCUSDT"
                or payload["interval"] != "1h"
                or not isinstance(rows, list)
                or len(rows) != 66
                or any(
                    set(r) != {"open_time_ms", "universe"} or set(r["universe"]) != set(SYMBOLS)
                    for r in rows
                )
            ):
                raise bad()
            parsed = rows_from_json(json.dumps(rows), "MOMENTUM_RANKING")
            if list(parsed) != replay["open_times_ms"]:
                raise bad("O universo deve cobrir todas as aberturas do replay.")
            if (
                hashlib.sha256(
                    json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
                != replay["sha256"]
            ):
                raise bad("O universo não corresponde ao hash do replay.")
            return rows
        except AppError as error:
            if error.code == "VALIDATION_ERROR":
                raise bad() from None
            raise
        except (KeyError, TypeError, ValueError):
            raise bad() from None

    async def verify_ws(self, base, replay, rows):
        query = urlencode(
            {
                "symbol": "BTCUSDT",
                "interval": "1h",
                "replay": replay["fixture"],
                "sha256": replay["sha256"],
            }
        )
        async with asyncio.timeout(max(30, self.settings.binance_timeout)):
            async with connect(
                base + "/ws/btcusdt@ranking?" + query,
                additional_headers={"Content-Type": "application/json"},
                open_timeout=self.settings.binance_timeout,
                close_timeout=1,
                max_size=MAX_BYTES,
                proxy=None,
            ) as socket:
                for row in rows:
                    await socket.send(json.dumps({"open_time_ms": row["open_time_ms"]}))
                    event = json.loads(
                        await asyncio.wait_for(socket.recv(), self.settings.binance_timeout)
                    )
                    if (
                        event["event"] != "ranking"
                        or event["symbol"] != "BTCUSDT"
                        or event["interval"] != "1h"
                        or json.dumps(event["observation"], sort_keys=True)
                        != json.dumps(row, sort_keys=True)
                    ):
                        raise bad()

    async def candles(self, client, symbol, interval, times):
        following, last = times[0], times[-1]
        step = INTERVALS[interval]
        result = []
        cutoff = time.time_ns() // 1_000_000
        while following <= last:
            page = await self.get(
                client,
                OFFICIAL_REST + "/api/v3/klines",
                {
                    "symbol": symbol,
                    "interval": interval,
                    "startTime": following,
                    "endTime": last,
                    "limit": 1000,
                },
            )
            if not isinstance(page, list) or not page or len(page) > 1000:
                raise bad("Histórico oficial incompleto para " + symbol + ".")
            try:
                parsed = parse_candles(page, interval, 1000)
            except AppError:
                raise bad("Candles oficiais inválidos para " + symbol + ".") from None
            if parsed[0].open_time_ms != following or parsed[-1].open_time_ms > last:
                raise bad("Lacuna, duplicata ou candle fora do período solicitado.")
            if any(c.close_time_ms >= cutoff for c in parsed):
                raise AppError(
                    "MOMENTUM_RANKING_CANDLE_NOT_CLOSED",
                    "O ranking exige histórico de candles encerrados.",
                    status=422,
                )
            result.extend(parsed)
            following = parsed[-1].open_time_ms + step
        if [c.open_time_ms for c in result] != times:
            raise bad("Histórico oficial sem cobertura exata.")
        return result

    async def official(self, client, required, interval, roc_period, liquidity_period):
        step = INTERVALS[interval]
        warmup = max(roc_period + 1, liquidity_period)
        start = required[0] - warmup * step
        if start < 0:
            raise AppError(
                "MOMENTUM_RANKING_COVERAGE_MISSING",
                "Histórico insuficiente para as janelas solicitadas.",
                status=422,
            )
        times = list(range(start, required[-1], step))
        histories = {}
        for symbol in SYMBOLS:
            histories[symbol] = await self.candles(client, symbol, interval, times)
        rows = []
        # A snapshot at t reads only candles that closed before t, with full warmup.
        with localcontext(INDICATOR_CONTEXT):
            for t in required:
                i = (t - start) // step
                universe = {}
                for symbol, candles in histories.items():
                    roc = (candles[i - 1].close / candles[i - 1 - roc_period].close - 1) * 100
                    liquidity = sum(
                        (c.quote_volume for c in candles[i - liquidity_period : i]), Decimal(0)
                    )
                    universe[symbol] = {
                        "roc": wire(roc.quantize(Decimal("0.000000000001"))),
                        "liquidity": wire(liquidity.quantize(Decimal("0.000000000001"))),
                    }
                rows.append({"open_time_ms": t, "universe": universe})
        return rows

    async def acquire(self, dataset, mode, roc_period=5, liquidity_period=20):
        if dataset["symbol"] != "BTCUSDT" or dataset["quote_asset"] != "USDT":
            raise AppError(
                "MOMENTUM_RANKING_DATASET_INCOMPATIBLE",
                "Momentum Ranking exige dataset BTCUSDT em USDT.",
                status=422,
            )
        if not 1 <= dataset["candle_count"] <= 100000:
            raise AppError(
                "MOMENTUM_RANKING_TOO_MANY_ROWS",
                "A fonte aceita até 100000 observações.",
                status=422,
            )
        rest, ws = self.endpoints(mode)
        required = [c.open_time_ms for c in self.store.candles(dataset["id"])]
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.binance_timeout, follow_redirects=False
            ) as client:
                replay = None
                if mode == "official":
                    rows = await self.official(
                        client, required, dataset["interval"], roc_period, liquidity_period
                    )
                else:
                    replay = self.manifest(await self.get(client, rest + "/v1/mock-info"))
                    if (
                        dataset["interval"] != "1h"
                        or not required
                        or not set(required).issubset(replay["open_times_ms"])
                    ):
                        raise AppError(
                            "MOMENTUM_RANKING_COVERAGE_MISSING",
                            "O replay 18 exige BTCUSDT/1h e aberturas cobertas pelo tutorial.",
                            status=422,
                        )
                    payload = await self.get(
                        client,
                        rest + "/v1/ranking",
                        {
                            "symbol": "BTCUSDT",
                            "interval": "1h",
                            "startTime": replay["open_times_ms"][0],
                            "endTime": replay["open_times_ms"][-1],
                            "limit": 1000,
                        },
                    )
                    rows = self.observations(payload, replay)
                    await self.verify_ws(ws, replay, rows)
                    by_time = {row["open_time_ms"]: row for row in rows}
                    rows = [by_time[t] for t in required]
                raw = json.dumps(rows)
                validate_auxiliary_sources(
                    "MOMENTUM_RANKING@2",
                    {"auxiliary_json": raw},
                    self.store.candles(dataset["id"]),
                    "BTCUSDT",
                )
                source = ExternalSourceRequest(
                    indicator_id="MOMENTUM_RANKING@2",
                    symbol="BTCUSDT",
                    currency="USDT",
                    name="Demonstração — Mockoon Momentum Ranking 18"
                    if replay
                    else f"Binance oficial — Ranking BTC/ETH · ROC {roc_period} · liquidez {liquidity_period}",
                    source="MOCK_MOMENTUM_RANKING@2 — HTTP/WebSocket"
                    if replay
                    else f"BINANCE_MOMENTUM_RANKING@2 — klines BTC/ETH · ROC {roc_period} · liquidez {liquidity_period} · PRIOR_CLOSE_ROC_QUOTE_VOLUME@1",
                    snapshot_json=raw,
                )
                return publish(
                    self.store,
                    source,
                    {
                        "mode": "MOCKOON_MOMENTUM_RANKING" if replay else "BINANCE_SPOT_KLINES",
                        "dataset_id": dataset["id"],
                        "universe_symbols": list(SYMBOLS),
                        "interval": dataset["interval"],
                        "transports": ["HTTP", "WebSocket"] if replay else ["HTTP"],
                        "replay": replay,
                        "methodology": "TUTORIAL_MOMENTUM_RANKING_18"
                        if replay
                        else "PRIOR_CLOSE_ROC_QUOTE_VOLUME@1",
                        "roc_period": 5 if replay else roc_period,
                        "liquidity_period": 20 if replay else liquidity_period,
                        "availability": "Synthetic tutorial snapshots; fixed BTC/ETH universe"
                        if replay
                        else "Only closed candles preceding open_time_ms; fixed BTC/ETH universe",
                    },
                )
        except AppError:
            raise
        except (httpx.HTTPError, WebSocketException, OSError, TimeoutError):
            raise AppError(
                "MOMENTUM_RANKING_PROVIDER_UNAVAILABLE",
                "Não foi possível consultar HTTP/WebSocket da fonte de ranking.",
                status=503,
            ) from None
        except (KeyError, TypeError, ValueError, IndexError):
            raise bad() from None
