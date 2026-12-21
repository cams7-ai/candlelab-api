"""Read-only HTTP/WS acquisition of the explicitly synthetic Market Making 10 replay."""

import asyncio
import json
from urllib.parse import urlparse

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from candlelab.application.external_sources import publish
from candlelab.domain.auxiliary_sources import validate_auxiliary_sources
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import ExternalSourceRequest
from candlelab.domain.market_making_replay import reconstruct, replay_times, invalid
from candlelab.infrastructure.store import digest

MAX_BYTES = 8 * 1024 * 1024


class MarketMakingProvider:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store

    def endpoints(self):
        rest, ws = (
            self.settings.market_making_mock_rest_url,
            self.settings.market_making_mock_ws_url,
        )
        if (
            not rest
            or not ws
            or urlparse(rest).scheme not in ("http", "https")
            or urlparse(ws).scheme not in ("ws", "wss")
        ):
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_MARKET_MAKING_MOCK_REST_URL e CANDLELAB_MARKET_MAKING_MOCK_WS_URL para o Mockoon Market Making 10.",
                status=503,
            )
        return rest.rstrip("/"), ws.rstrip("/")

    async def get(self, client, url, params=None):
        async with client.stream("GET", url, params=params) as response:
            if response.status_code != 200:
                raise AppError(
                    "MARKET_MAKING_PROVIDER_ERROR",
                    "O Mockoon rejeitou a consulta. Verifique o ambiente Market Making 10.",
                    status=502,
                )
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise invalid("A resposta do provedor excede 8 MiB.")
            return json.loads(body)

    async def replay_context(self):
        rest, _ = self.endpoints()
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.binance_timeout, follow_redirects=False
            ) as client:
                info = await self.get(client, rest + "/v1/mock-info")
            times = replay_times(info)
            if any(t % 3600000 for t in times):
                raise invalid("As aberturas do replay devem estar alinhadas em 1h UTC.")
            return {
                "available": True,
                "synthetic": True,
                "symbol": "BTCUSDT",
                "interval": "1h",
                "fixture": "MARKET_MAKING_10",
                "candle_count": len(times),
                "first_open_time_ms": times[0],
                "last_open_time_ms": times[-1],
            }
        except AppError:
            raise
        except (httpx.HTTPError, OSError, TimeoutError):
            raise AppError(
                "MARKET_MAKING_PROVIDER_UNAVAILABLE",
                "Não foi possível consultar o período do replay Market Making 10.",
                status=503,
            ) from None
        except (KeyError, TypeError, ValueError):
            raise invalid() from None

    async def reports(self, ws_url):
        async with asyncio.timeout(self.settings.binance_timeout + 3):
            async with connect(
                ws_url + "/ws/market-making-10",
                open_timeout=self.settings.binance_timeout,
                close_timeout=1,
                max_size=MAX_BYTES,
                proxy=None,
            ) as socket:
                reports = {}
                for _ in range(8):
                    wrapped = json.loads(await socket.recv())
                    event = wrapped["event"]
                    key = (event["s"], event["i"], event["t"])
                    if key in reports and reports[key] != wrapped:
                        raise invalid()
                    reports[key] = wrapped
                    if len(reports) == 2:
                        return list(reports.values())
                raise invalid("O replay WebSocket não forneceu as duas execuções esperadas.")

    async def acquire(self, dataset):
        rest, ws = self.endpoints()
        if dataset["symbol"] != "BTCUSDT" or dataset["quote_asset"] != "USDT":
            raise AppError(
                "MARKET_MAKING_DATASET_INCOMPATIBLE",
                "O replay Market Making 10 exige BTCUSDT em USDT.",
                status=422,
            )
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.binance_timeout, follow_redirects=False
            ) as client:
                info = await self.get(client, rest + "/v1/mock-info")
                times = replay_times(info)
                candles = list(self.store.candles(dataset["id"]))
                required = [c.open_time_ms for c in candles]
                if not required or not set(required).issubset(times):
                    raise AppError(
                        "MARKET_MAKING_COVERAGE_MISSING",
                        "O replay não cobre as aberturas desta sessão. Use os candles Market Making 10 do tutorial ou importe JSON.",
                        status=422,
                    )
                semaphore = asyncio.Semaphore(4)

                async def quote(stamp):
                    async with semaphore:
                        return await self.get(
                            client,
                            rest + "/api/v3/ticker/bookTicker",
                            {"symbol": "BTCUSDT", "openTime": stamp},
                        )

                async def quotes():
                    return await asyncio.gather(*(quote(stamp) for stamp in times))

                # A failing transport cancels the other requests before any source is published.
                async with asyncio.TaskGroup() as group:
                    quotes_task = group.create_task(quotes())
                    trades_task = group.create_task(
                        self.get(
                            client,
                            rest + "/api/v3/myTrades",
                            {
                                "symbol": "BTCUSDT",
                                "startTime": times[0],
                                "endTime": times[-1],
                                "limit": 1000,
                            },
                        )
                    )
                    reports_task = group.create_task(self.reports(ws))
                rows = reconstruct(
                    info, quotes_task.result(), trades_task.result(), reports_task.result()
                )
                by_time = {row["open_time_ms"]: row for row in rows}
                raw = json.dumps([by_time[t] for t in required])
                validate_auxiliary_sources(
                    "MARKET_MAKING@1", {"auxiliary_json": raw}, candles, "BTCUSDT"
                )
                source = ExternalSourceRequest(
                    indicator_id="MARKET_MAKING@1",
                    symbol="BTCUSDT",
                    currency="USDT",
                    name="Demonstração — Mockoon Market Making 10",
                    source="MOCK_MARKET_MAKING@1 — HTTP/WebSocket",
                    snapshot_json=raw,
                )
                return publish(
                    self.store,
                    source,
                    {
                        "mode": "MOCKOON_MARKET_MAKING",
                        "dataset_id": dataset["id"],
                        "replay": {
                            "fixture": "MARKET_MAKING_10",
                            "protocol": info["replay"]["protocol"],
                            "sha256": info["replay"]["sha256"],
                            "clock": "simulated",
                        },
                        "parameters": info["parameters"],
                        "transports": ["HTTP", "WebSocket"],
                        "executions_hash": digest(trades_task.result()),
                    },
                )
        except AppError:
            raise
        except ExceptionGroup as error:
            # TaskGroup wraps provider/validation errors; preserve their actionable message.
            def first(group):
                for item in group.exceptions:
                    if isinstance(item, AppError):
                        return item
                    if isinstance(item, BaseExceptionGroup):
                        found = first(item)
                        if found:
                            return found
                return None

            failure = first(error)
            if failure:
                raise failure from None
            raise AppError(
                "MARKET_MAKING_PROVIDER_ERROR",
                "Falha ao consultar HTTP/WebSocket do Mockoon Market Making 10. Verifique URLs e disponibilidade.",
                status=502,
            ) from None
        except (httpx.HTTPError, WebSocketException, OSError, TimeoutError):
            raise AppError(
                "MARKET_MAKING_PROVIDER_UNAVAILABLE",
                "Não foi possível acessar HTTP/WebSocket do Mockoon Market Making 10.",
                status=503,
            ) from None
        except (KeyError, TypeError, ValueError):
            raise invalid() from None
