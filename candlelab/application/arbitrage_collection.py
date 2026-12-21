"""Two-market acquisition, isolated from Scalping observations and replay clocks."""

import asyncio
import json
from contextlib import AsyncExitStack
from urllib.parse import urlparse

import httpx
from websockets.asyncio.client import connect

from candlelab.application.external_sources import publish
from candlelab.application.spot_collection import (
    SpotCollector,
    milliseconds,
    OFFICIAL_REST,
    OFFICIAL_WS,
)
from candlelab.application.arbitrage_replay import collect_replay, manifest
from candlelab.domain.arbitrage_observations import METHOD, observation
from candlelab.domain.auxiliary_sources import validate_auxiliary_sources
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import ExternalSourceRequest
from candlelab.domain.spot_observations import SpotState
from candlelab.domain.okx_observations import apply_book

from candlelab.infrastructure.store import clean, digest

OKX_REST = "https://openapi.okx.com"
OKX_WS = "wss://ws.okx.com/ws/v5/public"


class ArbitrageCollector(SpotCollector):
    method = METHOD
    replay_manifest = staticmethod(manifest)
    replay_error_code = "ARBITRAGE_INVALID_REPLAY"
    replay_source_name = "Arbitragem"

    @property
    def collections(self):
        return self.store.db.arbitrage_collections

    @property
    def observations(self):
        return self.store.db.arbitrage_observations

    def endpoints(self, mode):
        if mode == "official":
            return OFFICIAL_REST, OFFICIAL_WS
        rest, ws = self.settings.arbitrage_mock_rest_url, self.settings.arbitrage_mock_ws_url
        if (
            not rest
            or not ws
            or urlparse(rest).scheme not in ("http", "https")
            or urlparse(ws).scheme not in ("ws", "wss")
        ):
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_ARBITRAGE_MOCK_REST_URL e CANDLELAB_ARBITRAGE_MOCK_WS_URL para o ambiente Mockoon de arbitragem.",
                status=503,
            )
        return rest.rstrip("/"), ws.rstrip("/")

    def identity(self, mode, symbol, opening):
        return {
            "mode": mode,
            "symbol": symbol,
            "method": self.method,
            "provider_id": digest(self.endpoints(mode)),
            "open_time_ms": opening,
        }

    def save_observation(self, job, observed, collected_at):
        identity = self.identity(job["mode"], job["symbol"], observed["row"]["open_time_ms"])
        self.observations.update_one(
            {"_id": digest(identity)},
            {"$setOnInsert": {**identity, **observed, "collected_at_ms": collected_at}},
            upsert=True,
        )

    async def session(self, key, job):
        rest, ws = self.endpoints(job["mode"])
        async with httpx.AsyncClient(
            timeout=self.settings.binance_timeout, follow_redirects=False
        ) as client:
            if job["mode"] == "official":
                await self.collect_live(client, key, job, [(rest, ws), (OKX_REST, OKX_WS)])
                return
            info = await self.rest(client, rest, "/v1/mock-info")
            if info.get("synthetic") is not True:
                raise AppError(
                    "ARBITRAGE_INVALID_DATA", "O mock deve declarar dados sintéticos.", status=502
                )
            if info.get("replay") is not None:
                await collect_replay(self, client, info, key, job)
                return
            await self.collect_live(
                client, key, job, [(rest + "/a", ws + "/a"), (rest + "/b", ws + "/b")]
            )

    async def collect_live(self, client, key, job, endpoints):
        readers, states = [], []
        queue = asyncio.Queue(maxsize=20000)
        async with AsyncExitStack() as stack:
            try:
                for market, (rest, ws) in enumerate(endpoints):
                    state = SpotState(job["symbol"], milliseconds())
                    if market == 1 and job["mode"] == "official":
                        socket = await stack.enter_async_context(
                            connect(
                                ws,
                                open_timeout=self.settings.binance_timeout,
                                close_timeout=2,
                                max_size=2 * 1024 * 1024,
                                proxy=None,
                            )
                        )
                        inst = job["symbol"][:-4] + "-USDT"
                        await socket.send(
                            json.dumps(
                                {"op": "subscribe", "args": [{"channel": "books5", "instId": inst}]}
                            )
                        )
                        readers.append(asyncio.create_task(self.read_okx(socket, inst, queue)))
                        response = await self.rest(
                            client, rest, "/api/v5/market/books", {"instId": inst, "sz": 5}
                        )
                        if response.get("code") != "0" or len(response.get("data", [])) != 1:
                            raise AppError(
                                "ARBITRAGE_INVALID_DATA",
                                "Resposta inválida do livro OKX.",
                                status=502,
                            )
                        apply_book(state, response["data"][0], milliseconds())
                    else:
                        for name in ("depth", "bookTicker"):
                            socket = await stack.enter_async_context(
                                connect(
                                    f"{ws}/ws/{job['symbol'].lower()}@{name}",
                                    open_timeout=self.settings.binance_timeout,
                                    close_timeout=2,
                                    max_size=2 * 1024 * 1024,
                                    max_queue=1024,
                                    proxy=None,
                                )
                            )
                            readers.append(
                                asyncio.create_task(self.read(socket, (market, name), queue))
                            )
                        params = {"symbol": job["symbol"]}
                        state.snapshot(
                            await self.rest(
                                client, rest, "/api/v3/depth", {**params, "limit": 5000}
                            ),
                            milliseconds(),
                        )
                        state.ticker(
                            await self.rest(client, rest, "/api/v3/ticker/bookTicker", params),
                            milliseconds(),
                        )
                    states.append(state)
                opening = (milliseconds() // 60000 + 1) * 60000
                while milliseconds() < job["ends_at_ms"] and self.owned(key, job):
                    current = milliseconds()
                    while opening <= current:
                        observed = observation(states, opening)
                        if observed is not None:
                            self.save_observation(job, observed, current)
                            self.collections.update_one(
                                {"_id": key, "token": job["token"]},
                                {
                                    "$inc": {"observation_count": 1},
                                    "$set": {"last_open_time_ms": opening},
                                },
                            )
                        opening += 60000
                    for reader in readers:
                        if reader.done():
                            reader.result()
                    try:
                        (market, name), row, received = await asyncio.wait_for(
                            queue.get(), timeout=0.2
                        )
                    except asyncio.TimeoutError:
                        continue
                    if name == "okx_books":
                        apply_book(states[market], row, received)
                    elif name == "depth":
                        states[market].depth(row, received)
                    else:
                        states[market].ticker(row, received)
            finally:
                for reader in readers:
                    reader.cancel()
                await asyncio.gather(*readers, return_exceptions=True)

    async def read_okx(self, socket, instrument, queue):
        while True:
            try:
                payload = await asyncio.wait_for(socket.recv(), timeout=20)
            except asyncio.TimeoutError:
                await socket.send("ping")
                payload = await asyncio.wait_for(socket.recv(), timeout=10)
            if payload == "pong":
                continue
            received = milliseconds()
            message = json.loads(payload)
            if message.get("event") == "error":
                raise AppError(
                    "ARBITRAGE_PROVIDER_ERROR", "A OKX rejeitou a assinatura do livro.", status=502
                )
            if message.get("event") == "subscribe":
                continue
            if (
                message.get("arg") != {"channel": "books5", "instId": instrument}
                or len(message.get("data", [])) != 1
            ):
                raise AppError(
                    "ARBITRAGE_INVALID_DATA", "Stream de livro OKX inválido.", status=502
                )
            queue.put_nowait(((1, "okx_books"), message["data"][0], received))

    def acquire(self, dataset, mode):
        coverage, observations = self.coverage(dataset, mode)
        if not coverage["required"] or coverage["missing"]:
            raise AppError(
                "ARBITRAGE_COVERAGE_MISSING",
                "Não há quotes dos dois mercados para todas as aberturas da sessão. A coleta atual não recupera livros históricos; use um período já coletado, o replay Arbitragem 08 ou importe JSON.",
                [coverage],
                status=422,
            )
        raw = json.dumps([item["row"] for item in observations])
        if len(raw.encode()) > 8 * 1024 * 1024:
            raise AppError(
                "ARBITRAGE_SOURCE_TOO_LARGE",
                "A fonte excede 8 MiB. Reduza o período da sessão.",
                status=422,
            )
        validate_auxiliary_sources(
            "ARBITRAGE@1",
            {"auxiliary_json": raw},
            self.store.candles(dataset["id"]),
            dataset["symbol"],
        )
        official = mode == "official"
        source = ExternalSourceRequest(
            indicator_id="ARBITRAGE@1",
            symbol=dataset["symbol"],
            currency=dataset["quote_asset"],
            name=("Binance + OKX oficiais" if official else "Demonstração — Arbitragem A/B")
            + f" · {dataset['symbol']}",
            source=("BINANCE_OKX_SPOT@1" if official else "MOCK_ARBITRAGE@1") + f" · {METHOD}",
            snapshot_json=raw,
        )
        return publish(
            self.store,
            source,
            {
                "mode": "BINANCE_OKX_SPOT" if official else "MOCKOON_ARBITRAGE",
                "method": METHOD,
                "dataset_id": dataset["id"],
                "markets": ["Binance Spot", "OKX Spot"]
                if official
                else ["A sintético", "B sintético"],
                "capacity": "min(A.best_bid_qty,A.best_ask_qty,B.best_bid_qty,B.best_ask_qty)",
                "replay": observations[0].get("evidence", {}).get("replay"),
                "observations_hash": digest([clean(row) for row in observations]),
            },
        )
