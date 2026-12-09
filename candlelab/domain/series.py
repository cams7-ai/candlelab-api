"""Versioned presentation contract, separate from calculations and trading rules."""

from typing import Literal
from pydantic import BaseModel, ConfigDict


class SeriesDescriptor(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    label: str
    unit: str
    pane: str = "price"
    style: Literal["line", "histogram"] = "line"
    bounds: tuple[float, float] | None = None
    threshold_parameters: tuple[str, ...] = ()


THRESHOLDS = (
    "oversold",
    "overbought",
    "rsi_confirmation_min",
    "recovery",
    "rsi_min",
    "rsi_max",
)


def descriptor(key):
    if key == "rsi":
        return SeriesDescriptor(
            label=key, unit="index", pane="rsi", bounds=(0, 100), threshold_parameters=THRESHOLDS
        )
    if key in ("macd", "macd_signal"):
        return SeriesDescriptor(label=key, unit="price", pane="macd")
    if key == "volume_mean":
        return SeriesDescriptor(label=key, unit="volume", pane="volume_mean", style="histogram")
    if key in ("btc_position", "eth_short_position"):
        return SeriesDescriptor(label=key, unit="quantity", pane="positions")
    separate = {
        "roc": "percent",
        "adx": "index",
        "atr": "price",
        "spread_bps": "bps",
        "edge_bps": "bps",
        "flow": "ratio",
        "zscore": "index",
        "probability": "probability",
        "rank": "rank",
        "eth_price": "price",
    }
    if key in separate:
        return SeriesDescriptor(label=key, unit=separate[key], pane=key)
    return SeriesDescriptor(label=key, unit="price")


BANDS = ("sma", "bollinger_lower", "bollinger_upper")
EMA = ("ema_short", "ema_long")
MOMENTUM = ("roc", "ema", "volume_mean")
GRID = ("grid_center", "grid_lower", "grid_upper")
OUTPUTS = {
    "SMA_CROSS": ("sma_short", "sma_long"),
    "EMA_CROSS": EMA,
    "RSI_REVERSION": ("rsi",),
    "SMA_RSI_FILTER": ("sma_short", "sma_long", "rsi"),
    "TREND_FOLLOWING": EMA,
    "MOMENTUM": MOMENTUM,
    "MEAN_REVERSION": (*BANDS, "adx"),
    "GRID_TRADING": GRID,
    "BREAKOUT": ("resistance", "atr", "atr_stop"),
    "SWING_TRADING": ("support", "resistance", "sma"),
    "SCALPING": ("vwap", "spread_bps", "flow"),
    "ARBITRAGE": ("edge_bps",),
    "DCA": (),
    "MARKET_MAKING": ("bid", "ask"),
    "PAIRS_TRADING": ("zscore", "eth_price", "btc_position", "eth_short_position"),
    "MACHINE_LEARNING": ("probability",),
    "EMA_ADX_ATR": (*EMA, "adx", "atr", "atr_stop"),
    "RSI_BOLLINGER": (*BANDS, "rsi"),
    "BREAKOUT_VOLUME_ATR": ("resistance", "atr", "volume_mean", "atr_stop"),
    "MACD_EMA_RSI": ("macd", "macd_signal", "ema", "rsi"),
    "GRID_ADX_ATR": (*GRID, "adx", "atr"),
    "MOMENTUM_RANKING": (*MOMENTUM, "rank"),
    "RSI_CONFIRMATION": ("rsi",),
    "GRID_REGIME": ("adx", "atr"),
    "RANKING_CONFIRMATION": ("rank",),
    "EMA_DIRECTION": EMA,
    "ADX_CONFIRMATION": ("adx", "atr"),
    "BOLLINGER_RECOVERY": BANDS,
    "RSI_RECOVERY": ("rsi",),
    "VOLUME_CONFIRMATION": ("volume_mean",),
    "MACD_SIGNAL": ("macd", "macd_signal"),
    "EMA_CONFIRMATION": ("ema",),
    "RSI_RANGE": ("rsi",),
    "ATR_EXIT": ("atr_stop",),
}


def strategy_series(strategy_id, parameters):
    """Snapshot keys and rendering semantics, including every nested member prefix."""
    if strategy_id == "ORDER_COMBINATION@1":
        from candlelab.domain.order_composition import order_composition_series

        return order_composition_series(parameters)
    if strategy_id == "CUSTOM_COMBINATION@1":
        from candlelab.domain.combinations import CombinationDefinition

        definition = CombinationDefinition.model_validate_json(parameters["definition_json"])
        return definition_series(definition)
    from candlelab.domain.report_strategies import SPECS, report_series

    if strategy_id in SPECS:
        return report_series(strategy_id)
    from candlelab.domain.report_stop_strategies import is_stop_strategy, stop_series

    if is_stop_strategy(strategy_id):
        return stop_series(strategy_id)
    from candlelab.domain.report_final_strategies import is_final_strategy, final_series

    if is_final_strategy(strategy_id):
        return final_series(strategy_id)
    kind = strategy_id.split("@", 1)[0]
    keys = OUTPUTS[kind]
    if kind == "GRID_TRADING" and parameters.get("spacing_mode") == "atr":
        keys = (*keys, "atr")
    return {key: descriptor(key).model_dump(mode="json") for key in keys}


def definition_series(definition):
    if definition.kind != "custom":
        return strategy_series(definition.strategy_id, definition.parameters)
    result = {}
    for index, member in enumerate(definition.members, 1):
        nested = (
            definition_series(member.combination)
            if member.combination is not None
            else strategy_series(member.strategy_id, member.parameters)
        )
        result.update({f"member_{index}__{key}": value for key, value in nested.items()})
    return result


class IndicatorCatalogItem(BaseModel):
    required_interval: str | None = None
    id: str
    name: str
    parameters_schema: dict
    defaults: dict
    outputs: list[str]
    source: str
    initialization: str


class IndicatorCatalogResponse(BaseModel):
    items: list[IndicatorCatalogItem]
    aliases: dict[str, str] = {}
    contract_version: Literal["INDICATORS@2"] = "INDICATORS@2"
