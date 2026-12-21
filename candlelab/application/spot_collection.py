"""Bounded background acquisition with Mongo fencing and immutable minute observations."""

import asyncio
import json
import time
from contextlib import AsyncExitStack
from uuid import uuid4
from urllib.parse import urlparse

import httpx
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from websockets.asyncio.client import connect

from candlelab.application.external_sources import publish
from candlelab.application.spot_replay import collect_replay, manifest
from candlelab.domain.errors import AppError
from candlelab.domain.external_sources import ExternalSourceRequest
from candlelab.domain.spot_observations import METHOD, SpotState
from candlelab.domain.auxiliary_sources import validate_auxiliary_sources
from candlelab.infrastructure.store import clean, digest

OFFICIAL_REST = "https://data-api.binance.vision"
OFFICIAL_WS = "wss://data-stream.binance.vision"


def milliseconds():
    return time.time_ns() // 1_000_000


class SpotCollector:
    method = METHOD
    replay_manifest = staticmethod(manifest)
    replay_error_code = "SPOT_INVALID_REPLAY"
    replay_source_name = "Scalping"

    @property
    def collections(self):
        return self.store.db.spot_collections

    @property
    def observations(self):
        return self.store.db.spot_observations

    def __init__(self, settings, store):
        self.settings, self.store = settings, store
        self.tasks = {}

    def endpoints(self, mode):
        if mode == "official":
            return OFFICIAL_REST, OFFICIAL_WS
        rest, ws = (
            self.settings.scalping_spot_mock_rest_url,
            self.settings.scalping_spot_mock_ws_url,
        )
        if (
            not rest
            or not ws
            or urlparse(rest).scheme not in ("http", "https")
            or urlparse(ws).scheme not in ("ws", "wss")
        ):
            raise AppError(
                "PROVIDER_NOT_CONFIGURED",
                "Configure CANDLELAB_SCALPING_SPOT_MOCK_REST_URL e CANDLELAB_SCALPING_SPOT_MOCK_WS_URL para o mesmo ambiente Mockoon.",
                status=503,
            )
        return rest.rstrip("/"), ws.rstrip("/")

    def key(self, mode, symbol):
        return f"{mode}:{symbol}:{self.method}:{digest(self.endpoints(mode))}"

    def status(self, mode, symbol):
        row = self.collections.find_one({"_id": self.key(mode, symbol)})
        if not row:
            return {"status": "IDLE", "mode": mode, "symbol": symbol, "observation_count": 0}
        result = clean(row)
        if row["status"] in ("RUNNING", "STOPPING") and row["lease_until_ms"] < milliseconds():
            result.update(
                status="FAILED", error="A coleta foi interrompida ou expirou. Inicie outra coleta."
            )
        return result

    async def start(self, request):
        self.settings.instrument(request.symbol)
        self.endpoints(request.mode)
        key, stamp, token = self.key(request.mode, request.symbol), milliseconds(), str(uuid4())
        document = {
            "mode": request.mode,
            "symbol": request.symbol,
            "token": token,
            "status": "RUNNING",
            "started_at_ms": stamp,
            "ends_at_ms": stamp + request.duration_seconds * 1000,
            "lease_until_ms": stamp + (request.duration_seconds + 30) * 1000,
            "observation_count": 0,
            "error": None,
            "replay_fixture": None,
            "replay_sha256": None,
        }
        try:
            row = self.collections.find_one_and_update(
                {
                    "_id": key,
                    "$or": [
                        {"status": {"$nin": ["RUNNING", "STOPPING"]}},
                        {"lease_until_ms": {"$lt": stamp}},
                    ],
                },
                {"$set": document},
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            raise AppError(
                "COLLECTION_RUNNING",
                "Já existe uma coleta ativa para este ativo e fonte.",
                status=409,
            ) from None
        task = asyncio.create_task(self.run(key, document))
        self.tasks[token] = task
        task.add_done_callback(lambda _: self.tasks.pop(token, None))
        return clean(row)

    def stop(self, request):
        self.settings.instrument(request.symbol)
        self.collections.update_one(
            {"_id": self.key(request.mode, request.symbol), "status": "RUNNING"},
            {"$set": {"status": "STOPPING"}},
        )
        return self.status(request.mode, request.symbol)

    async def close(self):
        tokens = list(self.tasks)
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if tokens:
            self.collections.update_many(
                {"token": {"$in": tokens}, "status": {"$in": ["RUNNING", "STOPPING"]}},
                {"$set": {"status": "STOPPED", "finished_at_ms": milliseconds()}},
            )

    def owned(self, key, job):
        return (
            self.collections.find_one(
                {
                    "_id": key,
                    "token": job["token"],
                    "status": "RUNNING",
                    "lease_until_ms": {"$gte": milliseconds()},
                }
            )
            is not None
        )

    async def rest(self, client, base, path, params=None):
        for attempt in range(self.settings.binance_retries + 1):
            try:
                async with client.stream("GET", base + path, params=params) as response:
                    if response.status_code in (418, 429) or response.status_code >= 500:
                        delay = response.headers.get("Retry-After", str(2**attempt))
                        try:
                            delay = float(delay)
                        except ValueError:
                            delay = self.settings.max_retry_after + 1
                        if (
                            attempt == self.settings.binance_retries
                            or delay > self.settings.max_retry_after
                        ):
                            raise AppError(
                                "SPOT_PROVIDER_UNAVAILABLE",
                                "Limite ou indisponibilidade da fonte Spot. Tente novamente mais tarde.",
                                status=503,
                            )
                        await asyncio.sleep(max(0, delay))
                        continue
                    if response.status_code != 200:
                        raise AppError(
                            "SPOT_PROVIDER_ERROR", "A fonte Spot rejeitou a consulta.", status=502
                        )
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > 8 * 1024 * 1024:
                            raise AppError(
                                "SPOT_INVALID_DATA", "Resposta Spot excede 8 MiB.", status=502
                            )
                    return json.loads(data)
            except httpx.RequestError:
                if attempt == self.settings.binance_retries:
                    raise AppError(
                        "SPOT_PROVIDER_UNAVAILABLE", "Fonte Spot indisponível.", status=503
                    ) from None
                await asyncio.sleep(min(2**attempt, self.settings.max_retry_after))
        raise AssertionError("unreachable")

    async def replay_context(self):
        rest, _ = self.endpoints("mock")
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.binance_timeout, follow_redirects=False
            ) as client:
                info = await self.rest(client, rest, "/v1/mock-info")
            if not isinstance(info, dict) or info.get("synthetic") is not True:
                raise ValueError("invalid manifest")
            if info.get("replay") is None:
                return {"available": False, "reason": "LIVE_MOCK"}
            replay = self.replay_manifest(info, "BTCUSDT")
            times = replay["open_times_ms"]
            if any(t > 253402300799999 for t in times):
                raise ValueError("invalid timestamp")
            return {
                "available": True,
                "synthetic": True,
                "symbol": "BTCUSDT",
                "interval": "1h",
                "fixture": replay["fixture"],
                "first_open_time_ms": times[0],
                "last_open_time_ms": times[-1],
                "candle_count": len(times),
            }
        except (ValueError, TypeError, KeyError):
            raise AppError(
                self.replay_error_code, f"Manifesto do replay {self.replay_source_name} inválido.", status=502
            ) from None

    async def read(self, socket, name, queue):
        async for payload in socket:
            row = json.loads(payload)
            queue.put_nowait((name, row, milliseconds()))
        raise AppError(
            "SPOT_DISCONNECTED", "O stream Spot foi encerrado; ressincronize.", status=503
        )

    async def session(self, key, job):
        rest, ws = self.endpoints(job["mode"])
        readers = []
        queue = asyncio.Queue(maxsize=20000)
        async with AsyncExitStack() as stack:
            client = await stack.enter_async_context(
                httpx.AsyncClient(timeout=self.settings.binance_timeout, follow_redirects=False)
            )
            if job["mode"] == "mock":
                info = await self.rest(client, rest, "/v1/mock-info")
                if info.get("synthetic") is not True:
                    raise AppError(
                        "SPOT_INVALID_DATA",
                        "O provedor mock deve declarar dados sintéticos.",
                        status=502,
                    )
            if job["mode"] == "mock" and info.get("replay") is not None:
                await collect_replay(self, client, info, key, job)
                return
            try:
                # Open depth first, buffer events while fetching the REST snapshot.
                for name in ("depth", "aggTrade", "bookTicker"):
                    socket = await stack.enter_async_context(
                        connect(
                            f"{ws}/ws/{job['symbol'].lower()}@{name}",
                            open_timeout=self.settings.binance_timeout,
                            close_timeout=2,
                            ping_interval=20,
                            ping_timeout=20,
                            max_size=2 * 1024 * 1024,
                            max_queue=1024,
                            proxy=None,
                        )
                    )
                    readers.append(asyncio.create_task(self.read(socket, name, queue)))
                connected = milliseconds()
                state = SpotState(job["symbol"], connected)
                symbol = {"symbol": job["symbol"]}
                state.snapshot(
                    await self.rest(client, rest, "/api/v3/depth", {**symbol, "limit": 5000}),
                    milliseconds(),
                )
                state.ticker(
                    await self.rest(client, rest, "/api/v3/ticker/bookTicker", symbol),
                    milliseconds(),
                )
                cutoff = milliseconds()
                query = {**symbol, "startTime": cutoff - 60000, "endTime": cutoff, "limit": 1000}
                imported = 0
                while True:
                    rows = await self.rest(client, rest, "/api/v3/aggTrades", query)
                    if not isinstance(rows, list) or len(rows) > 1000:
                        raise AppError(
                            "SPOT_INVALID_DATA", "Página de negócios inválida.", status=502
                        )
                    for row in rows:
                        if row["T"] > cutoff:
                            raise AppError(
                                "SPOT_INVALID_DATA",
                                "Negócio fora da janela solicitada.",
                                status=502,
                            )
                        state.trade(row, milliseconds())
                    imported += len(rows)
                    if imported > 200000:
                        raise AppError(
                            "SPOT_INVALID_DATA", "Bootstrap excedeu 200000 negócios.", status=502
                        )
                    if len(rows) < 1000:
                        break
                    query = {
                        **symbol,
                        "fromId": rows[-1]["a"] + 1,
                        "endTime": cutoff,
                        "limit": 1000,
                    }
                opening = (milliseconds() // 60000 + 1) * 60000
                while milliseconds() < job["ends_at_ms"] and self.owned(key, job):
                    # A timer never reuses a newer quote for an earlier opening.
                    current = milliseconds()
                    while opening <= current:
                        observed = state.observation(opening)
                        if observed is not None:
                            identity = {
                                "mode": job["mode"],
                                "symbol": job["symbol"],
                                "method": self.method,
                                "provider_id": digest(self.endpoints(job["mode"])),
                                "open_time_ms": opening,
                            }
                            self.observations.update_one(
                                {"_id": digest(identity)},
                                {
                                    "$setOnInsert": {
                                        **identity,
                                        **observed,
                                        "collected_at_ms": current,
                                    }
                                },
                                upsert=True,
                            )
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
                        name, row, received = await asyncio.wait_for(queue.get(), timeout=0.2)
                    except asyncio.TimeoutError:
                        continue
                    if name == "depth":
                        state.depth(row, received)
                    elif name == "bookTicker":
                        state.ticker(row, received)
                    else:
                        state.trade(row, received, stream=True)
            finally:
                for reader in readers:
                    reader.cancel()
                await asyncio.gather(*readers, return_exceptions=True)

    async def run(self, key, job):
        status, message = "COMPLETED", None
        try:
            for attempt in range(4):
                try:
                    await asyncio.wait_for(
                        self.session(key, job),
                        timeout=max(0.1, (job["ends_at_ms"] - milliseconds()) / 1000),
                    )
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as error:
                    if not self.owned(key, job) or milliseconds() >= job["ends_at_ms"]:
                        break
                    if attempt == 3:
                        raise
                    self.collections.update_one(
                        {"_id": key, "token": job["token"]},
                        {
                            "$set": {
                                "error": error.message
                                if isinstance(error, AppError)
                                else "Falha na conexão Spot; ressincronizando."
                            }
                        },
                    )
                    await asyncio.sleep(min(2**attempt, 4))
        except asyncio.CancelledError:
            status = "STOPPED"
        except Exception as error:
            status, message = (
                "FAILED",
                error.message
                if isinstance(error, AppError)
                else "Não foi possível coletar os dados Spot. Verifique os provedores e tente novamente.",
            )
        finally:
            row = self.status(job["mode"], job["symbol"])
            if row.get("status") == "STOPPING":
                status = "STOPPED"
            self.collections.update_one(
                {"_id": key, "token": job["token"]},
                {"$set": {"status": status, "error": message, "finished_at_ms": milliseconds()}},
            )

    def coverage(self, dataset, mode):
        if dataset["candle_count"] > 100000:
            raise AppError(
                "SPOT_TOO_MANY_ROWS", "A fonte aceita até 100000 observações.", status=422
            )
        candles = list(self.store.candles(dataset["id"]))
        times = [c.open_time_ms for c in candles]
        rows = list(
            self.observations.find(
                {
                    "mode": mode,
                    "symbol": dataset["symbol"],
                    "method": self.method,
                    "provider_id": digest(self.endpoints(mode)),
                    "open_time_ms": {
                        "$gte": dataset["first_open_time_ms"],
                        "$lte": dataset["last_open_time_ms"],
                    },
                }
            )
        )
        by_time = {row["open_time_ms"]: row for row in rows}
        missing = [stamp for stamp in times if stamp not in by_time]
        return {
            "mode": mode,
            "symbol": dataset["symbol"],
            "required": len(times),
            "available": len(times) - len(missing),
            "missing": len(missing),
            "first_missing_open_time_ms": missing[0] if missing else None,
            "method": self.method,
        }, [by_time[t] for t in times if t in by_time]

    def acquire(self, dataset, mode):
        coverage, observations = self.coverage(dataset, mode)
        if not coverage["required"] or coverage["missing"]:
            raise AppError(
                "SPOT_COVERAGE_MISSING",
                "Não há observações coletadas para todas as aberturas do dataset. A coleta atual não recupera o livro histórico; importe um JSON ou use um período já coletado.",
                [coverage],
                status=422,
            )
        raw = json.dumps([row["row"] for row in observations])
        if len(raw.encode("utf-8")) > 8 * 1024 * 1024:
            raise AppError(
                "SPOT_SOURCE_TOO_LARGE",
                "A fonte excede 8 MiB. Reduza o período da sessão.",
                status=422,
            )
        validate_auxiliary_sources(
            "SCALPING@1",
            {"auxiliary_json": raw},
            self.store.candles(dataset["id"]),
            dataset["symbol"],
        )
        source = ExternalSourceRequest(
            indicator_id="SCALPING@1",
            symbol=dataset["symbol"],
            currency=dataset["quote_asset"],
            name=("Demonstração — APIs Binance Spot" if mode == "mock" else "Binance Spot oficial")
            + f" · {dataset['symbol']} · {METHOD}",
            source=("MOCK_SCALPING@1 — APIs Binance Spot" if mode == "mock" else "BINANCE_SPOT@1")
            + f" · {METHOD}",
            snapshot_json=raw,
        )
        return publish(
            self.store,
            source,
            {
                "mode": "MOCKOON_SPOT" if mode == "mock" else "BINANCE_SPOT",
                "method": self.method,
                "flow_window_ms": 60000,
                "max_quote_age_ms": 2000,
                "capacity": "min(best_bid_qty,best_ask_qty), estimated displayed liquidity",
                "dataset_id": dataset["id"],
                "replay": observations[0].get("evidence", {}).get("replay"),
                "observations_hash": digest([clean(row) for row in observations]),
            },
        )
