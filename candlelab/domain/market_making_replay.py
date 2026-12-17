"""Validate the tutorial 10 account replay and derive passive-fill observations."""

import hashlib
import json
import re
from decimal import Decimal, ROUND_DOWN, localcontext

from candlelab.domain.errors import AppError
from candlelab.domain.numbers import decimal_input


def invalid(message="Dados HTTP/WebSocket divergentes ou replay Market Making 10 inválido."):
    return AppError("MARKET_MAKING_INVALID_REPLAY", message, status=502)


def replay_times(info):
    try:
        replay = info["replay"]
        times = replay["open_times_ms"]
        if (
            info["synthetic"] is not True
            or info["symbol"] != "BTCUSDT"
            or replay["protocol"] != "MARKET_MAKING_ACCOUNT_REPLAY@1"
            or replay["fixture"] != "MARKET_MAKING_10"
            or not isinstance(replay["sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", replay["sha256"])
            or not isinstance(times, list)
            or len(times) != 66
            or any(type(t) is not int or not 0 <= t <= 253402300799999 for t in times)
            or any(b - a != 3600000 for a, b in zip(times, times[1:]))
            or info["parameters"]
            != {
                "initial_cash": "1000",
                "fee_rate": "0.001",
                "quantity_step": "0.000001",
                "stop_pct": "3",
            }
            or not isinstance(info["order_ids"], list)
            or len(info["order_ids"]) != 2
            or any(type(i) is not int or i < 0 for i in info["order_ids"])
            or len(set(info["order_ids"])) != 2
        ):
            raise invalid()
        return times
    except (KeyError, TypeError, ValueError):
        raise invalid() from None


def reconstruct(info, quotes, trades, reports):
    times = replay_times(info)

    def positive(value):
        result = decimal_input(value)
        if result <= 0:
            raise invalid()
        return result

    try:
        if (
            len(quotes) != len(times)
            or not isinstance(trades, list)
            or len(trades) != 2
            or len(reports) != 2
        ):
            raise invalid()
        rows = []
        for stamp, quote in zip(times, quotes):
            bid, ask = positive(quote["bidPrice"]), positive(quote["askPrice"])
            capacity = min(positive(quote["bidQty"]), positive(quote["askQty"]))
            if quote["symbol"] != "BTCUSDT" or bid > ask:
                raise invalid()
            rows.append(
                {
                    "open_time_ms": stamp,
                    "bid": quote["bidPrice"],
                    "ask": quote["askPrice"],
                    "capacity_base": format(capacity, "f"),
                    "maker_buy_filled": False,
                    "maker_sell_filled": False,
                }
            )
        if [t["orderId"] for t in trades] != info["order_ids"] or len(
            {t["id"] for t in trades}
        ) != 2:
            raise invalid()
        events = {item["event"]["t"]: item for item in reports}
        if len(events) != 2:
            raise invalid()
        with localcontext() as context:
            context.prec = 120
            cash, inventory, fee, step = (
                Decimal("1000"),
                Decimal(0),
                Decimal("0.001"),
                Decimal("0.000001"),
            )
            for side_index, trade in enumerate(trades):
                if (
                    trade["symbol"] != "BTCUSDT"
                    or trade["isMaker"] is not True
                    or type(trade["isBuyer"]) is not bool
                    or trade["isBuyer"] != (side_index == 0)
                    or any(
                        type(trade[k]) is not int or trade[k] < 0 for k in ("id", "orderId", "time")
                    )
                    or trade["commissionAsset"] != "USDT"
                ):
                    raise invalid()
                index = times.index(trade["time"])
                if index == 0:
                    raise invalid()
                price, quantity = positive(trade["price"]), positive(trade["qty"])
                previous = rows[index - 1]
                if price != Decimal(previous["bid" if trade["isBuyer"] else "ask"]):
                    raise invalid(
                        "O fill passivo deve corresponder à cotação da abertura anterior."
                    )
                limit = cash / (price * (1 + fee)) if trade["isBuyer"] else inventory
                expected = (
                    min(Decimal(rows[index]["capacity_base"]), limit) / step
                ).to_integral_value(rounding=ROUND_DOWN) * step
                if (
                    quantity != expected
                    or decimal_input(trade["quoteQty"]) != price * quantity
                    or decimal_input(trade["commission"]) != price * quantity * fee
                ):
                    raise invalid()
                wrapped = events[trade["id"]]
                event = wrapped["event"]
                if (
                    type(wrapped["subscriptionId"]) is not int
                    or wrapped["subscriptionId"] != 0
                    or event["e"] != "executionReport"
                    or event["x"] != "TRADE"
                    or event["X"] != "FILLED"
                    or event["m"] is not True
                    or event["s"] != trade["symbol"]
                    or event["S"] != ("BUY" if trade["isBuyer"] else "SELL")
                    or type(event["i"]) is not int
                    or event["i"] != trade["orderId"]
                    or type(event["T"]) is not int
                    or event["T"] != trade["time"]
                    or event["L"] != trade["price"]
                    or event["l"] != trade["qty"]
                    or event["n"] != trade["commission"]
                    or event["N"] != "USDT"
                    or event["p"] != trade["price"]
                    or event["q"] != trade["qty"]
                    or event["z"] != trade["qty"]
                    or event["Z"] != trade["quoteQty"]
                ):
                    raise invalid()
                rows[index]["maker_buy_filled" if trade["isBuyer"] else "maker_sell_filled"] = True
                gross, commission = price * quantity, price * quantity * fee
                cash += -gross - commission if trade["isBuyer"] else gross - commission
                inventory += quantity if trade["isBuyer"] else -quantity
        encoded = json.dumps(rows, sort_keys=True, separators=(",", ":"))
        if hashlib.sha256(encoded.encode()).hexdigest() != info["replay"]["sha256"]:
            raise invalid("As observações calculadas não correspondem ao hash do replay.")
        return rows
    except AppError as error:
        if error.code == "VALIDATION_ERROR":
            raise invalid() from None
        raise
    except (KeyError, TypeError, ValueError, IndexError):
        raise invalid() from None
