"""Individual signal rules. They consume an explicit frame and never execute orders."""

from decimal import Decimal as D
from candlelab.domain.indicators.kernels import population_deviation
from candlelab.domain.risk import percentage_target_price


def trend(f):
    f.values = {"ema_short": f.fast, "ema_long": f.slow}
    f.ready = f.old.get("slow") is not None
    f.buy = f.cross and f.c.close > max(f.fast, f.slow) if f.ready else False
    f.sell = f.slow is not None and f.c.close < f.slow


def mean_reversion(f):
    from candlelab.domain.components import bollinger_recovery

    bollinger_recovery(f)
    f.values["adx"] = f.adx
    f.ready = f.ready and f.adx is not None
    f.buy = f.buy and f.ready and f.adx < D(f.p.adx_limit)


def swing(f):
    f.values = {"support": f.support, "resistance": f.resistance, "sma": f.sma}
    f.ready = f.support is not None and f.sma is not None and f.previous_c is not None
    risk = f.c.close - f.support if f.ready else D(0)
    f.buy = (
        f.ready
        and risk > 0
        and f.c.low <= f.support * D("1.01")
        and f.c.close > f.previous_c.close
        and f.c.close > f.sma
        and (f.resistance - f.c.close) / risk >= D(f.p.min_reward_risk)
    )
    if f.buy and not f.state.position:
        f.state.level = f.resistance
    f.sell = (
        f.state.position and (f.c.close >= f.state.level or f.c.close < f.support)
        if f.ready
        else False
    )


def scalping(f):
    spread = (D(f.row["ask"]) / D(f.row["bid"]) - 1) * 10000
    f.values = {"vwap": f.vwap, "spread_bps": spread, "flow": D(f.row["flow"])}
    f.ready = f.vwap is not None and f.old.get("vwap") is not None and f.previous_c is not None
    f.buy = (
        f.ready
        and f.previous_c.close <= f.old["vwap"]
        and f.c.close > f.vwap
        and spread <= D(f.p.max_spread_bps)
        and D(f.row["flow"]) > 0
    )
    f.sell = f.state.position and (
        f.c.close >= percentage_target_price(f.state.entry, f.p.target_pct) or f.state.held >= f.p.max_hold
    )


def dca(f):
    f.ready = True
    f.buy = (
        f.state.buy_count < 3
        and f.state.count >= f.p.start_index
        and (f.state.count - f.p.start_index) % f.p.every_candles == 0
    )
    f.order = {"installments": 3}


def arbitrage(f):
    edge_a = D(f.row["bid_b"]) / D(f.row["ask"]) - 1
    edge_b = D(f.row["bid"]) / D(f.row["ask_b"]) - 1
    f.values = {"edge_bps": max(edge_a, edge_b) * 10000}
    f.ready = True
    f.buy = max(edge_a, edge_b) > D(f.p.min_edge_bps) / 10000 + D(f.p.transfer_rate)
    f.order = {"arbitrage_direction": "A_B" if edge_a >= edge_b else "B_A"}


def market_making(f):
    f.values = {"bid": D(f.row["bid"]), "ask": D(f.row["ask"])}
    f.ready, f.buy, f.sell = True, not f.state.position, f.state.position
    f.order = {
        "limit_price": D(f.row["ask"] if f.state.position else f.row["bid"]),
        "maker": True,
    }


def pairs(f):
    ratio = f.c.close / D(f.row["eth_close"])
    f.state.ratios.append(ratio)
    z = None
    if len(f.state.ratios) == f.p.period:
        avg = sum(f.state.ratios) / f.p.period
        std = population_deviation(f.state.ratios, avg, f.p.period)
        z = (ratio - avg) / std if std else D(0)
    f.values = {"zscore": z, "eth_price": D(f.row["eth_close"])}
    f.ready = z is not None
    f.buy = f.ready and z < -D(f.p.entry_z)
    f.sell = f.ready and (z >= 0 or z < -D(f.p.stop_z))


def machine_learning(f):
    probability = D(f.row["probability"])
    f.values = {"probability": probability}
    f.ready, f.buy, f.sell = (
        True,
        probability > D(f.p.buy_probability),
        probability < D(f.p.sell_probability),
    )


INDIVIDUAL_RULES = {
    "TREND_FOLLOWING": trend,
    "MEAN_REVERSION": mean_reversion,
    "SWING_TRADING": swing,
    "SCALPING": scalping,
    "DCA": dca,
    "ARBITRAGE": arbitrage,
    "MARKET_MAKING": market_making,
    "PAIRS_TRADING": pairs,
    "MACHINE_LEARNING": machine_learning,
}
