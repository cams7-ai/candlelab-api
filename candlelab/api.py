from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, Header, Query, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from candlelab.application.momentum_ranking_source import MomentumRankingProvider
from candlelab.application.machine_learning_source import MachineLearningProvider
from candlelab.application.pairs_trading_source import PairsTradingProvider
from candlelab.application.market_making_source import MarketMakingProvider
from candlelab.application.arbitrage_collection import ArbitrageCollector
from candlelab.application.spot_collection import SpotCollector
from candlelab.application.service import Service
from candlelab.application.external_sources import (
    publish as publish_external,
    get_source,
)
from candlelab.domain.external_sources import (
    ExternalSourceRequest,
    OpenInterestAcquisition,
    AnalystMockRequest,
    OpenInterestMockRequest,
    ScalpingAcquisition,
    MarketMakingAcquisition,
    PairsTradingAcquisition,
    MachineLearningAcquisition,
    MomentumRankingAcquisition,
    SpotCollectionRequest,
    SpotCollectionStop,
)
from candlelab.infrastructure.external_sources import ExternalProviders
from candlelab.config import Settings
from candlelab.domain.candles import MAX_TIME_MS, INTERVALS
from candlelab.domain.errors import AppError, invalid
from candlelab.domain.strategies import catalog, strategy_definition
from candlelab.domain.indicators.runtime import indicator_catalog, indicator_definition
from candlelab.domain.analysis import AnalysisRequest
from candlelab.domain.series import IndicatorCatalogResponse, IndicatorCatalogItem
from candlelab.domain.combinations import CombinationDefinition, CombinationResponse
from candlelab.infrastructure.binance import BinanceClient
from candlelab.infrastructure.cache import CandleCache
from candlelab.infrastructure.store import MongoStore, digest
from candlelab.schemas import (
    InstrumentsResponse,
    StrategiesResponse,
    StrategyResponse,
    BinanceRequest,
    CandleResponse,
    Dataset,
    DatasetCatalogEntry,
    EquityPoint,
    ErrorResponse,
    EventPoint,
    IndicatorPoint,
    Page,
    Run,
    WorkerQueueStats,
    RunRequest,
    Session,
    SessionRequest,
    VisualSourceRequest,
    TimeWindowRequest,
    SessionTimeWindow,
)


class BodyLimit:
    def __init__(self, app, maximum):
        self.app, self.maximum = app, maximum

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        length = dict(scope.get("headers", [])).get(b"content-length")
        try:
            if length is not None and int(length) > self.maximum:
                raise invalid("file", "Tamanho máximo da requisição excedido.")
        except ValueError:
            return await JSONResponse(invalid("body", "Content-Length inválido.").body(), 422)(
                scope, receive, send
            )
        except AppError as exc:
            return await JSONResponse(exc.body(), exc.status)(scope, receive, send)
        consumed = 0

        async def bounded_receive():
            nonlocal consumed
            message = await receive()
            consumed += len(message.get("body", b""))
            if consumed > self.maximum:
                raise HTTPException(
                    status_code=422, detail="Tamanho máximo da requisição excedido."
                )
            return message

        try:
            await self.app(scope, bounded_receive, send)
        except AppError as exc:
            await JSONResponse(exc.body(), exc.status)(scope, receive, send)


class Pagination:
    def __init__(
        self,
        cursor: Annotated[str | None, Query(max_length=2048)] = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    ):
        self.cursor, self.limit = cursor, limit


class TimeRange:
    def __init__(
        self,
        from_ms: Annotated[int | None, Query(ge=0, le=MAX_TIME_MS)] = None,
        to_ms: Annotated[int | None, Query(ge=0, le=MAX_TIME_MS)] = None,
    ):
        if from_ms is not None and to_ms is not None and from_ms > to_ms:
            raise invalid("from_ms", "Exija from_ms <= to_ms.")
        self.value = (from_ms, to_ms)


def create_app(settings=None, store=None, binance=None, cache=None, queue=None, external=None):
    settings = settings or Settings()
    owns_store = store is None
    owns_binance = binance is None
    owns_external = external is None
    external = external if external is not None else ExternalProviders(settings)
    store = store if store is not None else MongoStore(settings)
    binance = binance if binance is not None else BinanceClient(settings)
    cache = cache if cache is not None else CandleCache(settings)
    service = Service(settings, store, binance, queue=queue)
    spot = SpotCollector(settings, store)
    arbitrage = ArbitrageCollector(settings, store)
    market_making = MarketMakingProvider(settings, store)
    pairs_trading = PairsTradingProvider(settings, store)
    machine_learning = MachineLearningProvider(settings, store)
    momentum_ranking = MomentumRankingProvider(settings, store)

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(store.indexes)
        yield
        await spot.close()
        await arbitrage.close()
        if queue is None:
            service.queue.close()
        if owns_store:
            store.client.close()
        if owns_binance:
            binance.client.close()
        if owns_external:
            external.client.close()

    app = FastAPI(
        title="CandleLab API",
        version="0.5.0",
        lifespan=lifespan,
        responses={status: {"model": ErrorResponse} for status in (404, 409, 422, 502, 503)},
    )
    app.state.store = store
    app.state.service = service
    app.state.spot_collection = spot
    app.state.arbitrage_collection = arbitrage
    app.add_middleware(BodyLimit, maximum=settings.max_upload_bytes + 65536)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key"],
    )

    @app.exception_handler(AppError)
    async def app_error(request, exc):
        return JSONResponse(exc.body(), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        details = [
            {"field": ".".join(map(str, e["loc"])), "reason": e["msg"]} for e in exc.errors()
        ]
        return JSONResponse(
            {
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Requisição inválida.",
                    "details": details,
                }
            },
            422,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        if exc.status_code == 422:
            return JSONResponse(invalid("body", str(exc.detail)).body(), 422)
        return JSONResponse(
            {
                "error": {
                    "code": "HTTP_ERROR",
                    "message": str(exc.detail),
                    "details": [],
                }
            },
            exc.status_code,
        )

    @app.exception_handler(PyMongoError)
    async def mongo_error(request, exc):
        return JSONResponse(
            {
                "error": {
                    "code": "STORAGE_UNAVAILABLE",
                    "message": "MongoDB indisponível. Tente novamente.",
                    "details": [],
                }
            },
            503,
        )

    @app.get("/health")
    def health():
        store.ping()
        return {"status": "ok"}

    prefix = "/api/v1"

    @app.get(prefix + "/instruments", response_model=InstrumentsResponse)
    def instruments():
        return {
            "acquisition_limits": {
                "max_candles": settings.max_candles,
                "max_per_request": 1000,
                "interval_ms": INTERVALS,
            },
            "items": [
                {
                    "symbol": i.symbol,
                    "base_asset": i.base_asset,
                    "quote_asset": i.quote_asset,
                    "intervals": i.intervals,
                    "display_symbol": f"{i.base_asset}/{i.quote_asset}",
                }
                for i in settings.instruments
            ],
        }

    @app.get(prefix + "/indicators", response_model=IndicatorCatalogResponse)
    def indicators():
        from candlelab.domain.indicators.aliases import ALIASES

        return {
            "items": indicator_catalog(),
            "aliases": {key: alias.target for key, alias in ALIASES.items()},
        }

    @app.get(prefix + "/indicators/{indicator_id}", response_model=IndicatorCatalogItem)
    def indicator(indicator_id: str):
        return indicator_definition(indicator_id)

    @app.get(prefix + "/strategies", response_model=StrategiesResponse)
    def strategies():
        from candlelab.domain.strategy_aliases import ALIASES

        return {
            "items": catalog(),
            "aliases": {key: alias.target for key, alias in ALIASES.items()},
        }

    @app.get(prefix + "/strategies/{strategy_id}", response_model=StrategyResponse)
    def strategy(strategy_id: str):
        return strategy_definition(strategy_id)

    @app.get(prefix + "/strategy-combinations", response_model=Page[CombinationResponse])
    def combinations():
        return {"items": store.combinations(), "next_cursor": None}

    @app.post(
        prefix + "/strategy-combinations",
        response_model=CombinationResponse,
        status_code=201,
    )
    def create_combination(request: CombinationDefinition):
        return store.save_combination(request.model_dump())

    @app.put(
        prefix + "/strategy-combinations/{combination_id}",
        response_model=CombinationResponse,
    )
    def update_combination(combination_id: str, request: CombinationDefinition):
        return store.save_combination(request.model_dump(), combination_id)

    @app.delete(prefix + "/strategy-combinations/{combination_id}", status_code=204)
    def delete_combination(combination_id: str):
        store.delete_combination(combination_id)
        return Response(status_code=204)

    @app.get(prefix + "/external-sources")
    def external_sources(
        page: Annotated[Pagination, Depends()],
        indicator_id: Literal["OPEN_INTEREST@1", "ANALYST_PRICE_TARGET@1", "SCALPING@1"]
        | None = None,
        symbol: Annotated[str | None, Query(pattern=r"^[A-Z0-9]{2,30}$")] = None,
    ):
        query = {
            k: v
            for k, v in {"indicator_id": indicator_id, "symbol": symbol}.items()
            if v is not None
        }
        return store.page(
            "external_sources",
            query,
            page.limit,
            page.cursor,
            projection={"snapshot_json": 0},
        )

    @app.post(prefix + "/external-sources")
    def import_external_source(request: ExternalSourceRequest):
        settings.instrument(request.symbol)
        return publish_external(store, request)

    @app.post(prefix + "/external-sources/open-interest/binance")
    def acquire_open_interest(request: OpenInterestAcquisition):
        settings.instrument(request.symbol)
        normalized = external.open_interest(request)
        return publish_external(
            store,
            normalized,
            {
                "mode": "BINANCE_FUTURES_REPLAY" if request.mode == "replay" else "BINANCE_FUTURES",
                "query": request.model_dump(),
                **(
                    {"fixture": "REPORT_074", "data_kind": "historical_replay"}
                    if request.mode == "replay"
                    else {}
                ),
            },
        )

    @app.post(prefix + "/external-sources/open-interest/mockoon")
    def acquire_open_interest_mock(request: OpenInterestMockRequest):
        dataset = store.dataset(request.dataset_id)
        normalized = external.open_interest_mock(dataset)
        return publish_external(
            store, normalized, {"mode": "MOCKOON", "dataset_id": request.dataset_id}
        )

    @app.post(prefix + "/external-sources/analyst-mock")
    def acquire_analyst_mock(request: AnalystMockRequest):
        dataset = store.dataset(request.dataset_id)
        normalized = external.analyst_mock(dataset, request.currency)
        return publish_external(
            store, normalized, {"mode": "MOCKOON", "dataset_id": request.dataset_id}
        )

    @app.get(prefix + "/external-sources/scalping/replay-context")
    async def scalping_replay_context():
        return await spot.replay_context()

    @app.get(prefix + "/external-sources/scalping/collection")
    def spot_collection_status(symbol: str, mode: Literal["official", "mock"] = "official"):
        settings.instrument(symbol)
        return spot.status(mode, symbol)

    @app.post(prefix + "/external-sources/scalping/collection", status_code=202)
    async def start_spot_collection(request: SpotCollectionRequest):
        return await spot.start(request)

    @app.post(prefix + "/external-sources/scalping/collection/stop")
    def stop_spot_collection(request: SpotCollectionStop):
        return spot.stop(request)

    @app.get(prefix + "/external-sources/scalping/coverage")
    def scalping_coverage(dataset_id: str, mode: Literal["official", "mock"] = "official"):
        coverage, _ = spot.coverage(store.dataset(dataset_id), mode)
        return coverage

    @app.post(prefix + "/external-sources/scalping/spot")
    def acquire_spot_scalping(request: ScalpingAcquisition):
        return spot.acquire(store.dataset(request.dataset_id), request.mode)

    @app.get(prefix + "/external-sources/arbitrage/replay-context")
    async def arbitrage_replay_context():
        return await arbitrage.replay_context()

    @app.get(prefix + "/external-sources/arbitrage/collection")
    def arbitrage_status(symbol: str, mode: Literal["official", "mock"] = "official"):
        settings.instrument(symbol)
        return arbitrage.status(mode, symbol)

    @app.post(prefix + "/external-sources/arbitrage/collection", status_code=202)
    async def start_arbitrage_collection(request: SpotCollectionRequest):
        return await arbitrage.start(request)

    @app.post(prefix + "/external-sources/arbitrage/collection/stop")
    def stop_arbitrage_collection(request: SpotCollectionStop):
        return arbitrage.stop(request)

    @app.get(prefix + "/external-sources/arbitrage/coverage")
    def arbitrage_coverage(dataset_id: str, mode: Literal["official", "mock"] = "official"):
        coverage, _ = arbitrage.coverage(store.dataset(dataset_id), mode)
        return coverage

    @app.post(prefix + "/external-sources/arbitrage/spot")
    def acquire_arbitrage(request: ScalpingAcquisition):
        return arbitrage.acquire(store.dataset(request.dataset_id), request.mode)

    @app.get(prefix + "/external-sources/market-making/replay-context")
    async def market_making_replay_context():
        return await market_making.replay_context()

    @app.post(prefix + "/external-sources/market-making/mockoon")
    async def acquire_market_making_mock(request: MarketMakingAcquisition):
        dataset = store.dataset(request.dataset_id)
        return await market_making.acquire(dataset)

    @app.get(prefix + "/external-sources/pairs-trading/replay-context")
    async def pairs_trading_replay_context():
        return await pairs_trading.replay_context()

    @app.post(prefix + "/external-sources/pairs-trading/binance")
    async def acquire_pairs_trading_official(request: PairsTradingAcquisition):
        return await pairs_trading.acquire(store.dataset(request.dataset_id), "official")

    @app.post(prefix + "/external-sources/pairs-trading/mockoon")
    async def acquire_pairs_trading_mock(request: PairsTradingAcquisition):
        return await pairs_trading.acquire(store.dataset(request.dataset_id), "mock")

    @app.get(prefix + "/external-sources/machine-learning/replay-context")
    async def machine_learning_replay_context():
        return await machine_learning.replay_context()

    @app.post(prefix + "/external-sources/machine-learning/mockoon")
    async def acquire_machine_learning_mock(request: MachineLearningAcquisition):
        return await machine_learning.acquire(store.dataset(request.dataset_id))

    @app.post(prefix + "/external-sources/momentum-ranking/binance")
    async def acquire_momentum_ranking_official(request: MomentumRankingAcquisition):
        return await momentum_ranking.acquire(
            store.dataset(request.dataset_id),
            "official",
            request.roc_period,
            request.liquidity_period,
        )

    @app.post(prefix + "/external-sources/momentum-ranking/mockoon")
    async def acquire_momentum_ranking_mock(request: MomentumRankingAcquisition):
        return await momentum_ranking.acquire(store.dataset(request.dataset_id), "mock")

    @app.get(prefix + "/external-sources/{source_id}")
    def external_source(source_id: str):
        return get_source(store, source_id)

    @app.post(prefix + "/datasets", response_model=Dataset)
    async def upload(
        file: Annotated[UploadFile, File()],
        symbol: Annotated[str, Form(min_length=1, max_length=30)],
        interval: Annotated[str, Form(min_length=1, max_length=10)],
    ):
        try:
            raw = await file.read(settings.max_upload_bytes + 1)
            return await run_in_threadpool(service.upload, raw, file.filename, symbol, interval)
        finally:
            await file.close()

    @app.post(prefix + "/datasets/binance", response_model=Dataset)
    def acquire(request: BinanceRequest):
        return service.acquire(request)

    @app.get(
        prefix + "/datasets",
        response_model=Page[DatasetCatalogEntry],
        response_model_exclude_unset=True,
    )
    def datasets(page: Annotated[Pagination, Depends()], include_links: bool = False):
        return store.dataset_page(page.limit, page.cursor, include_links=include_links)

    @app.delete(prefix + "/datasets/{dataset_id}", status_code=204)
    def delete_dataset(dataset_id: str):
        store.delete_dataset(dataset_id)
        return Response(status_code=204)

    @app.get(prefix + "/datasets/{dataset_id}", response_model=Dataset)
    def dataset(dataset_id: str):
        return store.dataset(dataset_id)

    @app.get(prefix + "/datasets/{dataset_id}/candles", response_model=Page[CandleResponse])
    def candles(
        dataset_id: str,
        page: Annotated[Pagination, Depends()],
        times: Annotated[TimeRange, Depends()],
    ):
        store.dataset(dataset_id)
        key = "candles:v1:" + digest(
            {
                "id": dataset_id,
                "cursor": page.cursor,
                "limit": page.limit,
                "time": times.value,
            }
        )

        # Project public fields before caching: IDs from Mongo never enter the cache.
        def load():
            result = store.page(
                "candles",
                {"dataset_id": dataset_id},
                page.limit,
                page.cursor,
                times.value,
            )
            result["items"] = [
                CandleResponse.model_validate(c).model_dump() for c in result["items"]
            ]
            return result

        return cache.read(key, load)

    @app.get(prefix + "/datasets/{dataset_id}/visual-sources")
    def visual_sources(dataset_id: str):
        store.dataset(dataset_id)
        return {"items": store.visual_sources(dataset_id)}

    @app.post(prefix + "/datasets/{dataset_id}/visual-sources", response_model=Dataset)
    def link_visual_source(dataset_id: str, request: VisualSourceRequest):
        return store.link_visual_source(dataset_id, request.dataset_id, reused=request.reused)

    @app.get(prefix + "/datasets/{dataset_id}/visual-sources/{auxiliary_id}/usage")
    def visual_source_usage(dataset_id: str, auxiliary_id: str):
        return store.visual_source_usage(dataset_id, auxiliary_id)

    @app.delete(prefix + "/datasets/{dataset_id}/visual-sources/{auxiliary_id}", status_code=204)
    def delete_visual_source(dataset_id: str, auxiliary_id: str):
        store.delete_visual_source(dataset_id, auxiliary_id)
        return Response(status_code=204)

    @app.post(prefix + "/sessions", status_code=201, response_model=Session)
    def create_session(request: SessionRequest):
        return store.create_session(request.model_dump())

    @app.get(prefix + "/sessions", response_model=Page[Session])
    def sessions(page: Annotated[Pagination, Depends()]):
        return store.page("sessions", {"deleting": {"$ne": True}}, page.limit, page.cursor)

    @app.delete(prefix + "/sessions/{session_id}", status_code=204)
    def delete_session(session_id: str):
        store.delete_session(session_id)
        return Response(status_code=204)

    @app.get(prefix + "/sessions/{session_id}", response_model=Session)
    def session(session_id: str):
        return store.session(session_id)

    @app.get(
        prefix + "/sessions/{session_id}/time-windows",
        response_model=Page[SessionTimeWindow],
    )
    def time_windows(session_id: str, page: Annotated[Pagination, Depends()]):
        store.session(session_id)
        return store.page(
            "session_time_windows", {"session_id": session_id}, page.limit, page.cursor
        )

    @app.post(
        prefix + "/sessions/{session_id}/time-windows",
        status_code=201,
        response_model=SessionTimeWindow,
    )
    def create_time_window(session_id: str, request: TimeWindowRequest):
        return store.create_time_window(session_id, request.model_dump())

    @app.delete(prefix + "/sessions/{session_id}/time-windows/{window_id}", status_code=204)
    def delete_time_window(session_id: str, window_id: str):
        store.delete_time_window(session_id, window_id)
        return Response(status_code=204)

    @app.post(prefix + "/sessions/{session_id}/runs", status_code=202, response_model=Run)
    def create_run(
        session_id: str,
        request: RunRequest,
        idempotency_key: Annotated[str | None, Header(min_length=1, max_length=200)] = None,
    ):
        return service.run(session_id, request, idempotency_key)

    @app.post(prefix + "/sessions/{session_id}/quarterly-runs", status_code=202)
    def quarterly_runs(
        session_id: str,
        request: RunRequest,
        idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
    ):
        from candlelab.application.quarterly import create_quarterly

        return create_quarterly(service, session_id, request, idempotency_key)

    @app.post(prefix + "/sessions/{session_id}/analyses", status_code=202, response_model=Run)
    def create_analysis(
        session_id: str,
        request: AnalysisRequest,
        idempotency_key: Annotated[str | None, Header(min_length=1, max_length=200)] = None,
    ):
        return service.analyze(session_id, request, idempotency_key)

    @app.get(prefix + "/sessions/{session_id}/runs", response_model=Page[Run])
    def runs(session_id: str, page: Annotated[Pagination, Depends()]):
        store.session(session_id)
        return store.page("runs", {"session_id": session_id}, page.limit, page.cursor)

    @app.get(prefix + "/worker-queue", response_model=WorkerQueueStats)
    def worker_queue():
        return store.worker_queue_stats()

    @app.post(prefix + "/runs/{run_id}/cancel", response_model=Run)
    def cancel_run(run_id: str):
        return store.cancel_run(run_id)

    @app.delete(prefix + "/runs/{run_id}", status_code=204)
    def delete_run(run_id: str):
        store.delete_run(run_id)
        return Response(status_code=204)

    @app.get(prefix + "/runs/{run_id}", response_model=Run)
    def run(run_id: str):
        return store.run(run_id)

    @app.get(
        prefix + "/runs/{run_id}/series",
        response_model=Page[IndicatorPoint | EquityPoint | EventPoint],
    )
    def series(
        run_id: str,
        kind: Literal["indicators", "events", "equity", "equity_secondary"],
        page: Annotated[Pagination, Depends()],
        times: Annotated[TimeRange, Depends()],
    ):
        run = store.run(run_id)
        if run["status"] != "completed":
            raise AppError(
                "SERIES_UNAVAILABLE",
                "Séries disponíveis somente após conclusão.",
                status=409,
            )
        key = "series:v1:" + digest(
            {
                "id": run_id,
                "attempt_id": run["published_attempt_id"],
                "kind": kind,
                "cursor": page.cursor,
                "limit": page.limit,
                "time": times.value,
            }
        )
        return cache.read(
            key,
            lambda: store.page(
                "series",
                {
                    "run_id": run_id,
                    "attempt_id": run["published_attempt_id"],
                    "kind": kind,
                },
                page.limit,
                page.cursor,
                times.value,
            ),
        )

    return app


app = create_app()
