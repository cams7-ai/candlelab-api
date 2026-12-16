"""Explicit synthetic replay; wall-clock acquisition never enters this path."""

import hashlib
import json
import re
from contextlib import AsyncExitStack
from urllib.parse import urlencode

from websockets.asyncio.client import connect

from candlelab.domain.errors import AppError
from candlelab.domain.spot_observations import METHOD, SpotState
from candlelab.infrastructure.store import digest


def invalid():
    return AppError(
        "SPOT_INVALID_REPLAY",
        "Replay Spot inválido ou divergência entre REST e WebSocket.",
        status=502,
    )


def manifest(info, symbol):
    replay = info.get("replay")
    if not isinstance(replay, dict):
        raise invalid()
    openings = replay.get("open_times_ms")
    if (
        info.get("synthetic") is not True
        or info.get("symbol") != symbol
        or symbol != "BTCUSDT"
        or replay.get("protocol") != "SPOT_REPLAY@1"
        or replay.get("fixture") != "SCALPING_07"
        or not isinstance(replay.get("sha256"), str)
        or not re.fullmatch("[0-9a-f]{64}", replay["sha256"])
        or not isinstance(openings, list)
        or len(openings) != 66
        or any(type(t) is not int or t < 60000 or t % 3600000 for t in openings)
        or any(b - a != 3600000 for a, b in zip(openings, openings[1:]))
    ):
        raise invalid()
    return replay


async def collect_replay(collector, client, info, key, job):
    replay = manifest(info, job["symbol"])
    rest, ws = collector.endpoints("mock")
    query = urlencode({"replay": replay["fixture"], "sha256": replay["sha256"]})
    pending = []
    async with AsyncExitStack() as stack:
        sockets = {}
        for name in ("depth", "bookTicker", "aggTrade"):
            sockets[name] = await stack.enter_async_context(
                connect(
                    f"{ws}/ws/{job['symbol'].lower()}@{name}?{query}",
                    open_timeout=collector.settings.binance_timeout,
                    close_timeout=2,
                    max_size=2 * 1024 * 1024,
                    proxy=None,
                )
            )
        for opening in replay["open_times_ms"]:
            if not collector.owned(key, job):
                return
            params = {
                "symbol": job["symbol"],
                "openTime": opening,
                "sha256": replay["sha256"],
            }
            state = SpotState(job["symbol"], opening - 60000)
            book = await collector.rest(
                client, rest, "/api/v3/depth", {**params, "limit": 5000}
            )
            quote = await collector.rest(
                client, rest, "/api/v3/ticker/bookTicker", params
            )
            trades = await collector.rest(
                client,
                rest,
                "/api/v3/aggTrades",
                {
                    **params,
                    "startTime": opening - 60000,
                    "endTime": opening - 1,
                    "limit": 1000,
                },
            )
            if not isinstance(trades, list) or len(trades) != 2:
                raise invalid()
            if book.get("bids") != [
                [quote.get("bidPrice"), quote.get("bidQty")]
            ] or book.get("asks") != [[quote.get("askPrice"), quote.get("askQty")]]:
                raise invalid()
            state.snapshot(book, opening - 1000)
            state.ticker(quote, opening - 1000)
            for trade in trades:
                if not opening - 60000 <= trade["T"] < opening:
                    raise invalid()
                state.trade(trade, trade["T"])
            depth = json.loads(await sockets["depth"].recv())
            ticker = json.loads(await sockets["bookTicker"].recv())
            if (
                depth.get("E") != opening - 1
                or depth.get("b") != book["bids"]
                or depth.get("a") != book["asks"]
                or depth.get("U") != book["lastUpdateId"] + 1
                or depth.get("u") != depth.get("U")
                or ticker.get("u") != depth.get("u")
                or ticker.get("b") != quote["bidPrice"]
                or ticker.get("a") != quote["askPrice"]
                or ticker.get("B") != quote["bidQty"]
                or ticker.get("A") != quote["askQty"]
            ):
                raise invalid()
            state.depth(depth, opening - 1)
            state.ticker(ticker, opening - 1)
            for trade in trades:
                event = json.loads(await sockets["aggTrade"].recv())
                if {
                    k: v for k, v in event.items() if k not in ("e", "E", "s")
                } != trade or event.get("E") != trade["T"]:
                    raise invalid()
                state.trade(event, event["T"], stream=True)
            observed = state.observation(opening)
            if observed is None:
                raise invalid()
            # Preserve the provider's price precision (e.g. 95170.70), after
            # computing and validating the same top of book through SpotState.
            observed["row"]["bid"] = quote["bidPrice"]
            observed["row"]["ask"] = quote["askPrice"]
            observed["evidence"]["replay"] = {
                "fixture": replay["fixture"],
                "sha256": replay["sha256"],
                "protocol": replay["protocol"],
                "clock": "simulated",
            }
            pending.append(observed)
    encoded = json.dumps(
        [item["row"] for item in pending], sort_keys=True, separators=(",", ":")
    )
    if hashlib.sha256(encoded.encode()).hexdigest() != replay["sha256"]:
        raise invalid()
    # Check immutable rows before writing any part of a new replay.
    for observed in pending:
        identity = {
            "mode": "mock",
            "symbol": job["symbol"],
            "method": METHOD,
            "provider_id": digest((rest, ws)),
            "open_time_ms": observed["row"]["open_time_ms"],
        }
        existing = collector.store.db.spot_observations.find_one(
            {"_id": digest(identity)}
        )
        if existing and existing["row"] != observed["row"]:
            raise invalid()
    # Do not expose partial coverage when the provider fails midway through a replay.
    for observed in pending:
        if not collector.owned(key, job):
            return
        opening = observed["row"]["open_time_ms"]
        identity = {
            "mode": "mock",
            "symbol": job["symbol"],
            "method": METHOD,
            "provider_id": digest((rest, ws)),
            "open_time_ms": opening,
        }
        collector.store.db.spot_observations.update_one(
            {"_id": digest(identity)},
            {
                "$setOnInsert": {
                    **identity,
                    **observed,
                    "collected_at_ms": job["started_at_ms"],
                }
            },
            upsert=True,
        )
    collector.store.db.spot_collections.update_one(
        {"_id": key, "token": job["token"]},
        {
            "$set": {
                "observation_count": len(pending),
                "last_open_time_ms": pending[-1]["row"]["open_time_ms"],
                "replay_fixture": replay["fixture"],
                "replay_sha256": replay["sha256"],
            }
        },
    )
