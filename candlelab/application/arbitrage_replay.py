"""Mockoon conversational REST/WS replay; explicit simulated clock, no date shifting."""

import hashlib
import json
import re
from contextlib import AsyncExitStack
from urllib.parse import urlencode

from websockets.asyncio.client import connect

from candlelab.domain.arbitrage_observations import observation
from candlelab.domain.errors import AppError
from candlelab.domain.spot_observations import SpotState
from candlelab.infrastructure.store import digest


def invalid():
    return AppError(
        "ARBITRAGE_INVALID_REPLAY",
        "Replay de arbitragem inválido ou divergência entre HTTP e WebSocket.",
        status=502,
    )


def manifest(info, symbol):
    replay = info.get("replay")
    if not isinstance(replay, dict):
        raise invalid()
    times = replay.get("open_times_ms")
    if (
        info.get("synthetic") is not True
        or info.get("symbol") != symbol
        or symbol != "BTCUSDT"
        or replay.get("protocol") != "ARBITRAGE_REPLAY@1"
        or replay.get("fixture") != "ARBITRAGE_08"
        or not isinstance(replay.get("sha256"), str)
        or not re.fullmatch("[0-9a-f]{64}", replay["sha256"])
        or not isinstance(times, list)
        or len(times) != 66
        or any(type(t) is not int or t < 60000 or t % 3600000 for t in times)
        or any(b - a != 3600000 for a, b in zip(times, times[1:]))
    ):
        raise invalid()
    return replay


async def collect_replay(collector, client, info, key, job):
    replay = manifest(info, job["symbol"])
    rest, ws = collector.endpoints("mock")
    query = urlencode(
        {"replay": replay["fixture"], "sha256": replay["sha256"], "symbol": job["symbol"]}
    )
    pending = []
    async with AsyncExitStack() as stack:
        sockets = {}
        for market in ("a", "b"):
            for stream in ("depth", "bookTicker"):
                sockets[market, stream] = await stack.enter_async_context(
                    connect(
                        f"{ws}/{market}/ws/{job['symbol'].lower()}@{stream}?{query}",
                        additional_headers={"Content-Type": "application/json"},
                        open_timeout=collector.settings.binance_timeout,
                        close_timeout=2,
                        max_size=1024 * 1024,
                        proxy=None,
                    )
                )
        for opening in replay["open_times_ms"]:
            if not collector.owned(key, job):
                return
            states, prices = [], []
            params = {"symbol": job["symbol"], "openTime": opening, "sha256": replay["sha256"]}
            for market in ("a", "b"):
                book = await collector.rest(
                    client, rest, f"/{market}/api/v3/depth", {**params, "limit": 5000}
                )
                ticker = await collector.rest(
                    client, rest, f"/{market}/api/v3/ticker/bookTicker", params
                )
                if book.get("bids") != [[ticker.get("bidPrice"), ticker.get("bidQty")]] or book.get(
                    "asks"
                ) != [[ticker.get("askPrice"), ticker.get("askQty")]]:
                    raise invalid()
                state = SpotState(job["symbol"], opening - 60000)
                state.snapshot(book, opening - 1000)
                state.ticker(ticker, opening - 1000)
                events = []
                for stream in ("depth", "bookTicker"):
                    socket = sockets[market, stream]
                    await socket.send(json.dumps({"open_time_ms": opening}))
                    events.append(json.loads(await socket.recv()))
                depth, tick = events
                if (
                    depth.get("E") != opening - 1
                    or depth.get("b") != book["bids"]
                    or depth.get("a") != book["asks"]
                    or depth.get("U") != book["lastUpdateId"] + 1
                    or depth.get("u") != depth.get("U")
                    or tick.get("u") != depth.get("u")
                    or tick.get("b") != ticker["bidPrice"]
                    or tick.get("a") != ticker["askPrice"]
                    or tick.get("B") != ticker["bidQty"]
                    or tick.get("A") != ticker["askQty"]
                ):
                    raise invalid()
                state.depth(depth, opening - 1)
                state.ticker(tick, opening - 1)
                states.append(state)
                prices.extend([ticker["bidPrice"], ticker["askPrice"]])
            observed = observation(states, opening)
            if observed is None:
                raise invalid()
            # Preserve the fixture's decimal strings after validating both books.
            observed["row"].update(dict(zip(("bid", "ask", "bid_b", "ask_b"), prices)))
            observed["evidence"]["replay"] = {
                "fixture": replay["fixture"],
                "sha256": replay["sha256"],
                "protocol": replay["protocol"],
                "clock": "simulated",
            }
            pending.append(observed)
    encoded = json.dumps([o["row"] for o in pending], sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(encoded.encode()).hexdigest() != replay["sha256"]:
        raise invalid()
    for item in pending:
        existing = collector.observations.find_one(
            {"_id": digest(collector.identity("mock", job["symbol"], item["row"]["open_time_ms"]))}
        )
        if existing and existing["row"] != item["row"]:
            raise invalid()
    for item in pending:
        if not collector.owned(key, job):
            return
        collector.save_observation(job, item, job["started_at_ms"])
    collector.collections.update_one(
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
