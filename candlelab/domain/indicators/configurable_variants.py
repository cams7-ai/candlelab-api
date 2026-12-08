"""Configurable contracts reusing the historical numerical implementations."""

from typing import Literal

from pydantic import Field

from candlelab.domain.strategy_types import Window
from .calendar_variants import AnchoredAverage, AnchoredAverageParameters
from .extended import Period, MACDParameters, FirstEMA
from .factories import decimal_factory
from .full_ratings import FullRatings, RatingsParameters, OUTPUTS
from .kernels import MACDKernel, PriceChannel
from .session_components import DAY_MS
from .smoothing import MovingAverage


def initialization_field():
    return Field(
        default="first_close",
        title="Inicialização",
        json_schema_extra={
            "x-enum-labels": {
                "first_close": "Primeira observação",
                "sma_seed": "Média simples inicial",
            }
        },
    )


class EMAOptions(Period):
    initialization: Literal["first_close", "sma_seed"] = initialization_field()


class MACDOptions(MACDParameters):
    initialization: Literal["first_close", "sma_seed"] = initialization_field()


class DonchianOptions(Period):
    window: Literal["including_current", "previous_candles"] = Field(
        default="including_current",
        title="Janela de cálculo",
        json_schema_extra={
            "x-enum-labels": {
                "including_current": "Inclui o candle atual",
                "previous_candles": "Somente candles anteriores",
            }
        },
    )


class RatingOptions(RatingsParameters):
    group: Literal["all", "mas", "oscillators"] = Field(
        default="all",
        title="Grupo de componentes",
        json_schema_extra={
            "x-enum-labels": {
                "all": "Médias e osciladores",
                "mas": "Médias",
                "oscillators": "Osciladores",
            }
        },
    )
    ma_rules: Literal["confirmed_cloud", "unshifted_cloud"] = Field(
        default="confirmed_cloud",
        title="Regra da nuvem Ichimoku",
        json_schema_extra={
            "x-enum-labels": {
                "confirmed_cloud": "Nuvem formada 26 candles antes",
                "unshifted_cloud": "Nuvem sem deslocamento",
            }
        },
    )


class VWAPOptions(AnchoredAverageParameters):
    anchor: Literal[
        "dataset",
        "day",
        "week",
        "month",
        "quarter",
        "year",
        "new_high",
        "new_low",
        "dataset_period",
    ] = Field(
        default="day",
        title="Reinício do cálculo",
        json_schema_extra={
            "x-enum-labels": {
                "dataset": "Início do dataset",
                "day": "Dia UTC",
                "week": "Semana UTC",
                "month": "Mês UTC",
                "quarter": "Trimestre UTC",
                "year": "Ano UTC",
                "new_high": "Nova máxima",
                "new_low": "Nova mínima",
                "dataset_period": "Períodos desde o início do dataset",
            }
        },
    )
    source: Literal["close", "hl2", "hlc3", "ohlc4"] = Field(default="hlc3", title="Fonte de preço")
    period_days: Window = Field(
        default=3,
        title="Duração do período (dias)",
        description="Usado quando o reinício ocorre por períodos desde o início do dataset.",
    )


class ConfigurableEMA:
    def __init__(self, p):
        self.average = (
            MovingAverage(p.period, True) if p.initialization == "sma_seed" else FirstEMA(p.period)
        )

    def update(self, c):
        return {"value": self.average.update(c.close)}


class ConfigurableMACD:
    def __init__(self, p):
        self.calculator = MACDKernel(
            p.fast, p.slow, p.signal, first_close=p.initialization == "first_close"
        )

    def update(self, c):
        return self.calculator.update_values(c.close)


class ConfigurableDonchian(PriceChannel):
    def __init__(self, p):
        super().__init__(p.period, include_current=p.window != "previous_candles")


class ConfigurableVWAP(AnchoredAverage):
    def __init__(self, p, *, validate_clock=True):
        super().__init__(p, validate_clock=validate_clock)
        self.origin = None

    def update(self, c):
        if self.origin is None:
            self.origin = c.open_time_ms
        return super().update(c)

    def period_stamp(self, c):
        if self.p.anchor != "dataset_period":
            return super().period_stamp(c)
        return (c.open_time_ms - self.origin) // (self.p.period_days * DAY_MS)


def configurable_ratings(p):
    if p.ma_rules == "unshifted_cloud":
        return FullRatings(p)
    return decimal_factory(FullRatings)(p)


def register_configurable_variants(registry, spec):
    entries = {
        "EMA@3": (
            "Média exponencial — inicialização configurável",
            EMAOptions,
            ConfigurableEMA,
            ("value",),
            "close",
            "EXPLICIT_FIRST_CLOSE_OR_SMA_SEED",
        ),
        "MACD@3": (
            "MACD — períodos e inicialização configuráveis",
            MACDOptions,
            ConfigurableMACD,
            ("macd", "signal", "histogram"),
            "close",
            "EXPLICIT_FIRST_CLOSE_OR_SMA_SEEDED_EMAS",
        ),
        "DONCHIAN@3": (
            "Donchian — janela configurável",
            DonchianOptions,
            ConfigurableDonchian,
            ("upper", "lower"),
            "high_low",
            "EXPLICIT_INCLUDE_OR_EXCLUDE_CURRENT_CANDLE",
        ),
        "TECHNICAL_RATINGS@3": (
            "Technical Ratings — grupos e regras configuráveis",
            RatingOptions,
            FullRatings,
            OUTPUTS,
            "ohlcv",
            "EXPLICIT_GROUP_AND_ICHIMOKU_CLOUD_RULES",
        ),
        "ANCHORED_VWAP@3": (
            "VWAP — fonte e reinício configuráveis",
            VWAPOptions,
            ConfigurableVWAP,
            ("value", "upper", "lower"),
            "ohlcv_time",
            "EXPLICIT_SOURCE_CALENDAR_DATASET_PERIOD_OR_CAUSAL_EXTREME_ANCHOR",
        ),
    }
    for key, (name, params, constructor, outputs, source, initialization) in entries.items():
        # Legacy EMA/MACD and MA-only ratings seed in the caller's context.
        # Current ratings retain their existing fixed-context constructor.
        if key in {"EMA@3", "MACD@3"}:
            factory = constructor
        elif key == "TECHNICAL_RATINGS@3":
            factory = configurable_ratings
        else:
            factory = decimal_factory(constructor)
        registry[key] = spec(name, params, factory, outputs, source, initialization)
