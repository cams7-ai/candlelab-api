"""Causal Decimal indicators for the report expansion; no transport or portfolio state."""

from .kernels import candle_source

from collections import deque
from decimal import Decimal as D
from math import isqrt
from typing import Annotated

from pydantic import Field, model_validator

from candlelab.domain.strategy_types import Parameters, Window
from candlelab.domain.numbers import wire
from .kernels import stochastic_percentage, sum_products
from .smoothing import Wilder
from .kernels import SmoothingKernel, RollingWindow, MACDKernel, PriceChannel, true_range

PositiveDecimal = Annotated[str, Field(pattern=r"^[0-9]+(?:\.[0-9]+)?$", max_length=40)]


class Period(Parameters):
    period: Window = 20


class ATRPeriod(Period):
    period: Window = 14


class FirstEMA(SmoothingKernel):
    def __init__(self, period):
        super().__init__(period, True, first_close=True)


class Rolling(RollingWindow):
    """Window reductions retaining the historical public constructor."""


class CloseAverage:
    def __init__(self, calculator):
        self.calculator = calculator

    def update(self, c):
        return {"value": self.calculator.update(c.close)}


class Hull:
    def __init__(self, period):
        self.half, self.full, self.final = (
            Rolling(max(1, period // 2), "wma"),
            Rolling(period, "wma"),
            Rolling(max(1, isqrt(period)), "wma"),
        )

    def update(self, c):
        short, long = self.half.update(c.close), self.full.update(c.close)
        return {"value": self.final.update(None if long is None else 2 * short - long)}


class VolumeWeighted:
    def __init__(self, period):
        self.rows = deque(maxlen=period)
        self.period = period

    def update(self, c):
        self.rows.append((c.close, c.base_volume))
        volume = sum(v for _, v in self.rows)
        return {
            "value": sum_products((p for p, _ in self.rows), (v for _, v in self.rows)) / volume
            if len(self.rows) == self.period and volume
            else None
        }


class TrueRange:
    def __init__(self, period):
        self.previous = None
        self.average = Wilder(period)

    def update(self, c):
        tr = c.high - c.low if self.previous is None else true_range(c.high, c.low, self.previous)
        self.previous = c.close
        return {"value": self.average.update(tr)}


class MACDParameters(Parameters):
    fast: Window = 12
    slow: Window = 26
    signal: Window = 9

    @model_validator(mode="after")
    def ordered(self):
        if self.fast >= self.slow:
            raise ValueError("Exija fast < slow.")
        return self


class FirstMACD(MACDKernel):
    def __init__(self, p):
        super().__init__(p.fast, p.slow, p.signal, first_close=True)

    def update(self, c):
        return self.update_values(c.close)


class CCI:
    def __init__(self, period):
        self.rows, self.period = deque(maxlen=period), period

    def update(self, c):
        value = candle_source(c, "hlc3")
        self.rows.append(value)
        if len(self.rows) < self.period:
            return {"value": None}
        mean = sum(self.rows) / self.period
        deviation = sum(abs(v - mean) for v in self.rows) / self.period
        return {"value": (value - mean) / (D("0.015") * deviation) if deviation else None}


class Channel(PriceChannel):
    """Channel including the current candle."""


class StochasticParameters(Parameters):
    period: Window = 14
    smooth_k: Window = 3
    smooth_d: Window = 3


class Stochastic:
    def __init__(self, p):
        self.channel, self.k, self.d = Channel(p.period), Rolling(p.smooth_k), Rolling(p.smooth_d)

    def update(self, c):
        ch = self.channel.update(c)
        span = None if ch["upper"] is None else ch["upper"] - ch["lower"]
        raw = stochastic_percentage(c.close, ch["lower"], span) if span else None
        k = self.k.update(raw)
        return {"raw": raw, "k": k, "d": self.d.update(k)}


class KeltnerParameters(Parameters):
    period: Window = 20
    atr_period: Window = 10
    multiplier: PositiveDecimal = "1.5"

    @model_validator(mode="after")
    def positive(self):
        if not 0 < D(self.multiplier) <= 100:
            raise ValueError("Exija 0 < multiplier <= 100.")
        self.multiplier = wire(D(self.multiplier))
        return self


class Keltner:
    def __init__(self, p):
        self.mean, self.atr, self.factor = (
            FirstEMA(p.period),
            TrueRange(p.atr_period),
            D(p.multiplier),
        )

    def update(self, c):
        mean, atr = self.mean.update(c.close), self.atr.update(c)["value"]
        return {
            "mean": mean,
            "upper": None if atr is None else mean + atr * self.factor,
            "lower": None if atr is None else mean - atr * self.factor,
            "atr": atr,
        }


class SupertrendParameters(Parameters):
    period: Window = 10
    multiplier: PositiveDecimal = "3"

    @model_validator(mode="after")
    def positive(self):
        if not 0 < D(self.multiplier) <= 100:
            raise ValueError("Exija 0 < multiplier <= 100.")
        self.multiplier = wire(D(self.multiplier))
        return self


class Supertrend:
    def __init__(self, p):
        self.atr, self.factor = TrueRange(p.period), D(p.multiplier)
        self.upper = self.lower = self.previous = self.state = None

    def update(self, c):
        atr = self.atr.update(c)["value"]
        if atr is None:
            self.previous = c.close
            return dict(value=None, state=None, upper=None, lower=None, atr=None)
        upper, lower = (
            candle_source(c, "hl2") + self.factor * atr,
            candle_source(c, "hl2") - self.factor * atr,
        )
        if self.state is None:
            self.state = -1
        else:
            if self.previous <= self.upper:
                upper = min(upper, self.upper)
            if self.previous >= self.lower:
                lower = max(lower, self.lower)
            self.state = (
                (1 if c.close > upper else -1)
                if self.state == -1
                else (-1 if c.close < lower else 1)
            )
        self.previous, self.upper, self.lower = c.close, upper, lower
        return dict(
            value=lower if self.state == 1 else upper,
            state=D(self.state),
            upper=upper,
            lower=lower,
            atr=atr,
        )


class SARParameters(Parameters):
    start: PositiveDecimal = "0.02"
    increment: PositiveDecimal = "0.02"
    maximum: PositiveDecimal = "0.2"

    @model_validator(mode="after")
    def ordered(self):
        if not 0 < D(self.start) <= D(self.maximum) <= 1 or not 0 < D(self.increment) <= 1:
            raise ValueError("Exija 0 < start <= maximum <= 1 e 0 < increment <= 1.")
        for k in ("start", "increment", "maximum"):
            setattr(self, k, wire(D(getattr(self, k))))
        return self


class ParabolicSAR:
    def __init__(self, p):
        self.start, self.increment, self.maximum = D(p.start), D(p.increment), D(p.maximum)
        self.bull, self.value, self.extreme, self.acceleration = True, None, None, self.start
        self.previous = deque(maxlen=2)

    def update(self, c):
        if self.value is None:
            self.value, self.extreme = c.low, c.high
        else:
            value = self.value + self.acceleration * (self.extreme - self.value)
            if self.bull:
                value = min(value, *(p.low for p in self.previous))
                if c.low < value:
                    self.bull, value, self.extreme, self.acceleration = (
                        False,
                        self.extreme,
                        c.low,
                        self.start,
                    )
                elif c.high > self.extreme:
                    self.extreme, self.acceleration = (
                        c.high,
                        min(self.maximum, self.acceleration + self.increment),
                    )
            else:
                value = max(value, *(p.high for p in self.previous))
                if c.high > value:
                    self.bull, value, self.extreme, self.acceleration = (
                        True,
                        self.extreme,
                        c.high,
                        self.start,
                    )
                elif c.low < self.extreme:
                    self.extreme, self.acceleration = (
                        c.low,
                        min(self.maximum, self.acceleration + self.increment),
                    )
            self.value = value
        self.previous.append(c)
        return {"value": self.value, "state": D(1 if self.bull else -1)}


class PivotParameters(Parameters):
    left: Window = 4
    right: Window = 2


class Pivots:
    def __init__(self, p):
        self.left, self.right = p.left, p.right
        self.rows = deque(maxlen=p.left + p.right + 1)

    def update(self, c):
        self.rows.append(c)
        high = low = confirmed_at = None
        if len(self.rows) == self.rows.maxlen:
            pivot = self.rows[self.left]
            high = pivot.high if pivot.high == max(r.high for r in self.rows) else None
            low = pivot.low if pivot.low == min(r.low for r in self.rows) else None
            if high is not None or low is not None:
                confirmed_at = D(pivot.open_time_ms)
        return dict(high=high, low=low, pivot_time_ms=confirmed_at)


class Momentum:
    def __init__(self, period):
        self.rows, self.previous, self.period = deque(maxlen=period), None, period

    def update(self, c):
        value = c.close - self.rows[0] if len(self.rows) == self.period else None
        acceleration = (
            value - self.previous if value is not None and self.previous is not None else None
        )
        self.previous = value
        self.rows.append(c.close)
        return dict(value=value, acceleration=acceleration)


class RangeMeanParameters(Period):
    period: Window = 5


class TrueRangeMean:
    def __init__(self, period):
        self.range, self.mean = TrueRange(1), Rolling(period)

    def update(self, c):
        return {"value": self.mean.update(self.range.update(c)["value"])}


def register_extended(registry, spec):
    entries = {
        "TRUE_RANGE_MEAN@1": (
            "Média simples do True Range",
            RangeMeanParameters,
            lambda p: TrueRangeMean(p.period),
            ("value",),
            "ohlc",
            "FIRST_TR_HIGH_LOW_SMA",
        ),
        "ATR@2": (
            "ATR Wilder — primeiro TR incluído",
            ATRPeriod,
            lambda p: TrueRange(p.period),
            ("value",),
            "ohlc",
            "FIRST_TR_HIGH_LOW_WILDER",
        ),
        "WMA@1": (
            "Média ponderada linear",
            Period,
            lambda p: CloseAverage(Rolling(p.period, "wma")),
            ("value",),
            "close",
            "FULL_WINDOW_LINEAR_WEIGHTS",
        ),
        "HMA@1": (
            "Média de Hull",
            Period,
            lambda p: Hull(p.period),
            ("value",),
            "close",
            "FLOOR_HALF_AND_INTEGER_SQRT",
        ),
        "VWMA@1": (
            "Média ponderada por volume",
            Period,
            lambda p: VolumeWeighted(p.period),
            ("value",),
            "close_base_volume",
            "FULL_WINDOW_ZERO_VOLUME_NULL",
        ),
        "CCI@1": (
            "Commodity Channel Index",
            Period,
            lambda p: CCI(p.period),
            ("value",),
            "hlc3",
            "MEAN_ABSOLUTE_DEVIATION_ZERO_NULL",
        ),
        "STOCHASTIC@1": (
            "Estocástico lento",
            StochasticParameters,
            Stochastic,
            ("raw", "k", "d"),
            "hlc",
            "FULL_WINDOWS_ZERO_RANGE_NULL",
        ),
        "KELTNER@1": (
            "Canal Keltner",
            KeltnerParameters,
            Keltner,
            ("mean", "upper", "lower", "atr"),
            "ohlc",
            "FIRST_VALUE_EMA_FIRST_TR_WILDER",
        ),
        "SUPERTREND@1": (
            "Supertrend",
            SupertrendParameters,
            Supertrend,
            ("value", "state", "upper", "lower", "atr"),
            "ohlc",
            "FIRST_TR_WILDER_INITIAL_BEARISH",
        ),
        "PARABOLIC_SAR@1": (
            "Parabolic SAR",
            SARParameters,
            ParabolicSAR,
            ("value", "state"),
            "ohlc",
            "BULLISH_SEED_TWO_PRIOR_EXTREMES",
        ),
        "PIVOTS@1": (
            "Pivôs confirmados",
            PivotParameters,
            Pivots,
            ("high", "low", "pivot_time_ms"),
            "high_low",
            "CONFIRM_RIGHT_BARS_NO_BACKFILL_TIES_ALLOWED",
        ),
        "MOMENTUM@1": (
            "Momentum absoluto e aceleração",
            Period,
            lambda p: Momentum(p.period),
            ("value", "acceleration"),
            "close",
            "DIFFERENCE_PRIOR_CLOSE_WINDOW",
        ),
    }
    registry.update({key: spec(*values) for key, values in entries.items()})
