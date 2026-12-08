"""Causal trend references and long-horizon momentum for the report expansion."""

from .kernels import sum_products
from .kernels import candle_source

from collections import deque
from decimal import Decimal as D
from typing import Annotated
from pydantic import Field, StrictInt, model_validator
from candlelab.domain.strategy_types import Parameters, Window
from candlelab.domain.numbers import decimal_input, wire
from . import Bands
from .extended import FirstEMA, Rolling, Channel, TrueRange, CCI, PositiveDecimal
from .smoothing import Wilder
from .oscillator_components import ROCSeries, AtLeastTwo


class BBTrendParameters(Parameters):
    short: Window = Field(default=20, title="Período curto")
    long: Window = Field(default=50, title="Período longo")
    deviations: PositiveDecimal = Field(
        default="2",
        title="Desvios-padrão",
        json_schema_extra={"x-decimal-minimum": "0.1", "x-decimal-maximum": "10"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.deviations = wire(decimal_input(self.deviations, "deviations"))
        if self.short >= self.long or not D(".1") <= D(self.deviations) <= 10:
            raise ValueError("Exija short < long e desvios em [0.1,10].")
        return self


class WoodiesParameters(Parameters):
    main: Window = Field(default=14, title="CCI principal")
    turbo: Window = Field(default=6, title="CCI turbo")

    @model_validator(mode="after")
    def ordered(self):
        if self.turbo >= self.main:
            raise ValueError("Exija turbo < main.")
        return self


class ATRFactor(Parameters):
    multiplier: PositiveDecimal = Field(
        default="3",
        title="Multiplicador do ATR",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.multiplier = wire(decimal_input(self.multiplier, "multiplier"))
        if not 0 <= D(self.multiplier) <= 100:
            raise ValueError("Exija multiplier em [0,100].")
        return self


class ChandelierParameters(ATRFactor):
    lookback: Window = Field(default=22, title="Janela de extremos")
    atr_period: Window = Field(default=22, title="Período do ATR")


class KrollParameters(ATRFactor):
    multiplier: PositiveDecimal = Field(
        default="1",
        title="Multiplicador do ATR",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )
    lookback: Window = Field(default=10, title="Janela de extremos")
    atr_period: Window = Field(default=10, title="Período do ATR")
    stop_window: Window = Field(default=9, title="Segunda janela de stops")


class VolatilityStopParameters(ATRFactor):
    multiplier: PositiveDecimal = Field(
        default="2",
        title="Multiplicador do ATR",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )
    period: Window = Field(default=20, title="Período do ATR")


class PMOParameters(Parameters):
    first_period: AtLeastTwo = Field(default=35, title="Primeiro filtro (alfa 2/período)")
    second_period: AtLeastTwo = Field(default=20, title="Segundo filtro (alfa 2/período)")
    signal: Window = Field(default=10, title="Sinal (EMA convencional)")


class SpecialKParameters(Parameters):
    signal_period: Window = Field(default=100, title="Período de cada SMA do sinal duplo")


Shift = Annotated[StrictInt, Field(ge=0, le=10000)]


class AlligatorParameters(Parameters):
    jaw_period: Window = Field(default=13, title="Período da mandíbula")
    teeth_period: Window = Field(default=8, title="Período dos dentes")
    lips_period: Window = Field(default=5, title="Período dos lábios")
    jaw_shift: Shift = Field(default=8, title="Deslocamento da mandíbula")
    teeth_shift: Shift = Field(default=5, title="Deslocamento dos dentes")
    lips_shift: Shift = Field(default=3, title="Deslocamento dos lábios")


class DaysParameters(Parameters):
    days: Window = Field(default=5, title="Dias UTC anteriores completos")


class PeriodicVWAPParameters(Parameters):
    days: Window = Field(default=3, title="Duração do período desde o início (dias)")


class BBTrend:
    def __init__(self, p):
        self.short, self.long = Bands(p.short, p.deviations), Bands(p.long, p.deviations)

    def update(self, c):
        mean, lower, upper = self.short.update(c.close)
        long_mean, long_lower, long_upper = self.long.update(c.close)
        return {
            "value": 100 * (abs(lower - long_lower) - abs(upper - long_upper)) / mean
            if long_mean is not None
            else None
        }


class WoodiesCCI:
    def __init__(self, p):
        self.main, self.turbo = CCI(p.main), CCI(p.turbo)

    def update(self, c):
        return dict(main=self.main.update(c)["value"], turbo=self.turbo.update(c)["value"])


class Chandelier:
    def __init__(self, p):
        self.channel, self.atr, self.factor = (
            Channel(p.lookback),
            TrueRange(p.atr_period),
            D(p.multiplier),
        )

    def update(self, c):
        channel = self.channel.update(c)
        atr = self.atr.update(c)["value"]
        ready = channel["upper"] is not None and atr is not None
        return dict(
            long_stop=channel["upper"] - self.factor * atr if ready else None,
            short_stop=channel["lower"] + self.factor * atr if ready else None,
        )


class ChandeKroll:
    def __init__(self, p):
        self.raw = Chandelier(p)
        self.long, self.short = Rolling(p.stop_window, "max"), Rolling(p.stop_window, "min")

    def update(self, c):
        raw = self.raw.update(c)
        return dict(
            long_stop=self.long.update(raw["long_stop"]),
            short_stop=self.short.update(raw["short_stop"]),
        )


class CustomEMA(FirstEMA):
    def __init__(self, period):
        super().__init__(period)
        self.alpha = D(2) / period


class PMO:
    def __init__(self, p):
        self.roc, self.first, self.second, self.signal = (
            ROCSeries(1),
            CustomEMA(p.first_period),
            CustomEMA(p.second_period),
            FirstEMA(p.signal),
        )

    def update(self, c):
        first = self.first.update(self.roc.update(c.close))
        value = self.second.update(first * 10 if first is not None else None)
        return dict(value=value, signal=self.signal.update(value))


SPECIAL_K_COMPONENTS = (
    (10, 10, 1),
    (15, 10, 2),
    (20, 10, 3),
    (30, 15, 4),
    (40, 50, 1),
    (65, 65, 2),
    (75, 75, 3),
    (100, 100, 4),
    (195, 130, 1),
    (265, 130, 2),
    (390, 130, 3),
    (530, 195, 4),
)


class SpecialK:
    def __init__(self, p):
        self.nodes = [
            (ROCSeries(period), Rolling(smooth), weight)
            for period, smooth, weight in SPECIAL_K_COMPONENTS
        ]
        self.first_signal, self.second_signal = Rolling(p.signal_period), Rolling(p.signal_period)

    def update(self, c):
        values = [
            (smooth.update(roc.update(c.close)), weight) for roc, smooth, weight in self.nodes
        ]
        value = (
            sum_products((v for v, _ in values), (w for _, w in values))
            if all(v is not None for v, _ in values)
            else None
        )
        return dict(value=value, signal=self.second_signal.update(self.first_signal.update(value)))


class DelayedValue:
    def __init__(self, shift):
        self.rows = deque(maxlen=shift + 1)

    def update(self, value):
        self.rows.append(value)
        return self.rows[0] if len(self.rows) == self.rows.maxlen else None


class Alligator:
    def __init__(self, p):
        self.nodes = [
            (Wilder(period), DelayedValue(shift))
            for period, shift in (
                (p.jaw_period, p.jaw_shift),
                (p.teeth_period, p.teeth_shift),
                (p.lips_period, p.lips_shift),
            )
        ]

    def update(self, c):
        middle = candle_source(c, "hl2")
        return dict(
            zip(
                ("jaw", "teeth", "lips"),
                (delay.update(average.update(middle)) for average, delay in self.nodes),
            )
        )


class VolatilityStop:
    def __init__(self, p):
        self.atr, self.factor, self.line, self.bull, self.high, self.low = (
            TrueRange(p.period),
            D(p.multiplier),
            None,
            True,
            None,
            None,
        )

    def update(self, c):
        atr = self.atr.update(c)["value"]
        if atr is None:
            return {"value": None}
        distance = atr * self.factor
        if self.line is None:
            self.line, self.high, self.low = c.close - distance, c.close, c.close
        else:
            self.high, self.low = max(self.high, c.close), min(self.low, c.close)
            candidate = (
                max(self.line, self.high - distance)
                if self.bull
                else min(self.line, self.low + distance)
            )
            bull = c.close >= candidate
            if bull != self.bull:
                self.high = self.low = c.close
                candidate = c.close - distance if bull else c.close + distance
            self.line, self.bull = candidate, bull
        return {"value": self.line}
