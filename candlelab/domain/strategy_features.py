"""Declarative dependencies for existing strategies, independent of portfolio state."""

from candlelab.domain.components import RECIPES
from candlelab.domain.indicators.runtime import IndicatorGraph

DEPENDENCIES = {
    "TREND_FOLLOWING": {"direction"},
    "MOMENTUM": {"roc", "ema", "volume"},
    "MEAN_REVERSION": {"bands", "volatility"},
    "GRID_TRADING": {"channel"},
    "BREAKOUT": {"channel", "volatility"},
    "SWING_TRADING": {"channel", "sma"},
    "SCALPING": {"vwap"},
    "ARBITRAGE": set(),
    "DCA": set(),
    "MARKET_MAKING": set(),
    "PAIRS_TRADING": set(),
    "MACHINE_LEARNING": set(),
    "RSI_CONFIRMATION": {"rsi"},
    "GRID_REGIME": {"volatility"},
    "RANKING_CONFIRMATION": set(),
    "EMA_DIRECTION": {"direction"},
    "ADX_CONFIRMATION": {"volatility"},
    "BOLLINGER_RECOVERY": {"bands"},
    "RSI_RECOVERY": {"rsi"},
    "VOLUME_CONFIRMATION": {"volume"},
    "MACD_SIGNAL": {"macd"},
    "EMA_CONFIRMATION": {"ema"},
    "RSI_RANGE": {"rsi"},
    "ATR_EXIT": {"volatility"},
    "GRID_ORDERS": set(),
}


def dependencies(kind, parameters):
    if kind in RECIPES:
        result = set().union(*(DEPENDENCIES[c] for c in RECIPES[kind]))
    else:
        result = set(DEPENDENCIES[kind])
    if kind == "GRID_ADX_ATR" or (kind == "GRID_TRADING" and parameters.spacing_mode == "atr"):
        result.add("volatility")
    return result


def feature_values(kind, p, candle, graph: IndicatorGraph):
    required = dependencies(kind, p)
    values = dict.fromkeys(
        (
            "fast",
            "slow",
            "ema",
            "sma",
            "mean",
            "lower",
            "upper",
            "atr",
            "adx",
            "rsi",
            "macd",
            "signal",
            "roc",
            "resistance",
            "support",
            "volume_mean",
            "vwap",
        )
    )

    def read(key, **parameters):
        return graph.read(key + "@1", parameters, candle)

    if "direction" in required:
        values["fast"] = read("EMA", period=p.short_window)["value"]
        values["slow"] = read("EMA", period=p.long_window)["value"]
    if "ema" in required:
        values["ema"] = read("EMA", period=p.ema_period)["value"]
    if "sma" in required:
        values["sma"] = read("SMA", period=20)["value"]
    if "bands" in required:
        result = read("BOLLINGER", period=p.period, deviations=p.deviations)
        values.update({key: result[key] for key in ("mean", "lower", "upper")})
    if "volatility" in required:
        values.update(
            read("VOLATILITY", period=getattr(p, "atr_period", getattr(p, "adx_period", 14)))
        )
    if "rsi" in required:
        values["rsi"] = read("RSI", period=p.rsi_period)["value"]
    if "macd" in required:
        values.update(read("MACD"))
    if "roc" in required:
        values["roc"] = read("ROC", period=p.roc_period)["value"]
    if "channel" in required:
        result = read("DONCHIAN", period=p.lookback)
        values.update(support=result["lower"], resistance=result["upper"])
    if "volume" in required:
        values["volume_mean"] = read("VOLUME_MEAN", period=p.volume_period)["value"]
    if "vwap" in required:
        values["vwap"] = read("VWAP")["value"]
    return values
