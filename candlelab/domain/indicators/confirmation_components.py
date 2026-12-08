"""Close-confirmed divergence, reversal and prior UTC-block pivot references."""

from .kernels import candle_source

from collections import deque
from decimal import Decimal as D
from typing import Annotated
from pydantic import Field, StrictInt, model_validator
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import decimal_input, wire
from candlelab.domain.strategy_types import Parameters, Window
from .extended import (
    Pivots,
    PivotParameters,
    Momentum,
    FirstMACD,
    MACDParameters,
    Stochastic,
    StochasticParameters,
    PositiveDecimal,
)
from .oscillator_components import SeriesRSI
from .session_components import UniformClock


class DivergenceParameters(Parameters):
    left: Window = Field(default=5, title="Barras à esquerda do pivô")
    right: Window = Field(default=5, title="Barras à direita para confirmação")
    min_distance: Window = Field(default=5, title="Distância mínima entre pivôs")
    max_distance: Window = Field(default=60, title="Distância máxima entre pivôs")

    @model_validator(mode="after")
    def distances(self):
        if self.min_distance > self.max_distance:
            raise ValueError("Exija min_distance <= max_distance.")
        return self


class RSIDivergenceParameters(DivergenceParameters):
    rsi_period: Window = Field(default=14, title="Período do RSI")


class Thresholds(Parameters):
    oversold: PositiveDecimal = Field(
        default="30",
        title="Limite inferior do RSI",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )
    overbought: PositiveDecimal = Field(
        default="70",
        title="Limite superior do RSI",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.oversold = wire(decimal_input(self.oversold, "oversold"))
        self.overbought = wire(decimal_input(self.overbought, "overbought"))
        if not 0 <= D(self.oversold) < D(self.overbought) <= 100:
            raise ValueError("Exija 0 <= oversold < overbought <= 100.")
        return self


class KnoxvilleParameters(DivergenceParameters, Thresholds):
    momentum_period: Window = Field(default=20, title="Período do momentum absoluto")
    rsi_period: Window = Field(default=21, title="Período do RSI de filtro")


class ReversalParameters(Thresholds):
    oversold: PositiveDecimal = Field(
        default="20",
        title="Limite inferior de K",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )
    overbought: PositiveDecimal = Field(
        default="80",
        title="Limite superior de K",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )
    fast: Window = Field(default=12, title="EMA rápida do MACD")
    slow: Window = Field(default=26, title="EMA lenta do MACD")
    stoch_period: Window = Field(default=14, title="Amplitude do estocástico")
    smooth_k: Window = Field(default=3, title="Suavização SMA de K")

    @model_validator(mode="after")
    def ordered(self):
        if self.fast >= self.slow:
            raise ValueError("Exija fast < slow.")
        return self


class Divergence:
    def __init__(self, p, knoxville=False):
        self.p, self.knoxville = p, knoxville
        self.pivots = Pivots(PivotParameters(left=p.left, right=p.right))
        self.oscillator = Momentum(p.momentum_period) if knoxville else SeriesRSI(p.rsi_period)
        self.filter = SeriesRSI(p.rsi_period) if knoxville else None
        self.rows, self.filter_history = (
            deque(maxlen=p.right + 1),
            deque(maxlen=p.max_distance + p.right + 1),
        )
        self.previous, self.index = {}, -1

    def update(self, c):
        self.index += 1
        oscillator = (
            self.oscillator.update(c)["value"]
            if self.knoxville
            else self.oscillator.update(c.close)
        )
        filtered = self.filter.update(c.close) if self.filter else None
        self.rows.append((self.index, oscillator, c.open_time_ms))
        self.filter_history.append((self.index, filtered))
        pivots = self.pivots.update(c)
        bullish, bearish, origin = D(0), D(0), None
        for side in ("high", "low"):
            price = pivots[side]
            if price is None:
                continue
            index, current, time = self.rows[0]
            old = self.previous.get(side)
            if old is not None:
                previous_index, previous_price, previous_oscillator = old
                distance = index - previous_index
                ready = (
                    self.p.min_distance <= distance <= self.p.max_distance
                    and current is not None
                    and previous_oscillator is not None
                )
                detected = ready and (
                    price > previous_price and current < previous_oscillator
                    if side == "high"
                    else price < previous_price and current > previous_oscillator
                )
                if detected and self.knoxville:
                    # Only the oscillator interval between central pivots; confirmation bars are excluded.
                    filters = [
                        v
                        for i, v in self.filter_history
                        if previous_index <= i <= index and v is not None
                    ]
                    detected = bool(filters) and (
                        max(filters) >= D(self.p.overbought)
                        if side == "high"
                        else min(filters) <= D(self.p.oversold)
                    )
                if detected:
                    if side == "high":
                        bearish = D(-1)
                    else:
                        bullish = D(1)
                    origin = D(time)
            # Consecutive same-side pivots, including those with unavailable oscillators.
            self.previous[side] = (index, price, current)
        result = dict(oscillator=oscillator, bullish=bullish, bearish=bearish, pivot_time_ms=origin)
        if self.knoxville:
            result["filter_rsi"] = filtered
        return result


class Reversal:
    def __init__(self, p):
        self.macd = FirstMACD(MACDParameters(fast=p.fast, slow=p.slow, signal=1))
        self.stoch = Stochastic(
            StochasticParameters(period=p.stoch_period, smooth_k=p.smooth_k, smooth_d=1)
        )
        self.lower, self.upper, self.previous = D(p.oversold), D(p.overbought), None

    def update(self, c):
        macd, k = self.macd.update(c)["macd"], self.stoch.update(c)["k"]
        condition = None
        if k is not None:
            condition = D(0)
            if self.previous is not None:
                if macd > 0 and self.previous <= 0 and k < self.lower:
                    condition = D(1)
                elif macd < 0 and self.previous >= 0 and k > self.upper:
                    condition = D(-1)
        self.previous = macd
        return dict(macd=macd, stoch_k=k, condition=condition)


BlockHours = Annotated[StrictInt, Field(ge=1, le=24)]


class BlockParameters(Parameters):
    hours: BlockHours = Field(default=8, title="Duração do bloco UTC (horas)")

    @model_validator(mode="after")
    def divides_day(self):
        if 24 % self.hours:
            raise ValueError("A duração do bloco deve dividir 24 horas.")
        return self


class MissedParameters(BlockParameters):
    hours: BlockHours = Field(default=24, title="Duração do bloco UTC (horas)")


class PriorBlock:
    def __init__(self, hours):
        self.clock, self.span = UniformClock(), hours * 3600000
        self.block, self.first, self.last = None, None, None
        self.count = 0
        self.high = self.low = self.close = self.pivot = None

    def complete(self):
        return (
            self.block is not None
            and self.first == self.block * self.span
            and self.last.close_time_ms == (self.block + 1) * self.span - 1
            and self.count == self.span // self.clock.step
        )

    def update(self, c):
        self.clock.update(c)
        if self.span % self.clock.step:
            raise invalid("interval", "A duração do candle deve dividir o bloco UTC.")
        block = c.open_time_ms // self.span
        changed = block != self.block
        if changed:
            self.pivot = candle_source(self, "hlc3") if self.complete() else None
            self.block, self.first, self.count = block, c.open_time_ms, 0
            self.high, self.low = c.high, c.low
        self.high, self.low, self.close = max(self.high, c.high), min(self.low, c.low), c.close
        self.count += 1
        self.last = c
        return changed, self.complete()


class BlockPivot:
    def __init__(self, p):
        self.block = PriorBlock(p.hours)

    def update(self, c):
        self.block.update(c)
        return dict(value=self.block.pivot)


class MissedPivot:
    def __init__(self, p):
        self.block, self.touched = PriorBlock(p.hours), False

    def update(self, c):
        changed, complete = self.block.update(c)
        if changed:
            self.touched = False
        pivot = self.block.pivot
        if pivot is not None and c.low <= pivot <= c.high:
            self.touched = True
        return dict(
            pivot=pivot,
            missed_pivot=pivot if complete and pivot is not None and not self.touched else None,
        )
