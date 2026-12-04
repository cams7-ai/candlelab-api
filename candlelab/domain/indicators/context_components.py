"""Causal context indicators: averages, regression, UTC volume and session masks."""

from collections import deque
from decimal import Decimal as D
from typing import Annotated, Literal
from pydantic import Field, StrictInt, model_validator
from candlelab.domain.strategy_types import Parameters, Window
from candlelab.domain.numbers import decimal_input, wire
from .extended import Rolling, Pivots, PositiveDecimal
from .oscillator_components import AtLeastTwo
from .session_components import UniformClock, DAY_MS


class CrossParameters(Parameters):
    fast: Window = Field(default=9, title="SMA rápida")
    slow: Window = Field(default=21, title="SMA lenta")

    @model_validator(mode="after")
    def ordered(self):
        if self.fast >= self.slow:
            raise ValueError("Exija fast < slow.")
        return self


class RibbonParameters(Parameters):
    short: Window = Field(default=5, title="Primeira SMA")
    medium: Window = Field(default=10, title="Segunda SMA")
    long: Window = Field(default=20, title="Terceira SMA")
    longest: Window = Field(default=40, title="Quarta SMA")

    @model_validator(mode="after")
    def ordered(self):
        if not self.short < self.medium < self.long < self.longest:
            raise ValueError("Exija short < medium < long < longest.")
        return self


class RegressionParameters(Parameters):
    period: AtLeastTwo = Field(default=120, title="Janela de regressão")
    multiplier: PositiveDecimal = Field(
        default="2",
        title="Desvios dos resíduos",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.multiplier = wire(decimal_input(self.multiplier, "multiplier"))
        if not 0 <= D(self.multiplier) <= 100:
            raise ValueError("Exija multiplier em [0,100].")
        return self


class FractalParameters(Parameters):
    wing: Window = Field(default=2, title="Barras de cada lado")


class RelativeTimeParameters(Parameters):
    days: Window = Field(default=5, title="Dias anteriores por horário")
    mode: Literal["regular", "cumulative"] = Field(default="regular", title="Modo de volume")


HourStart = Annotated[StrictInt, Field(ge=0, le=23)]
HourEnd = Annotated[StrictInt, Field(ge=0, le=24)]


class SessionParameters(Parameters):
    start_a: HourStart = Field(default=7, title="Início A (hora UTC)")
    end_a: HourEnd = Field(default=15, title="Fim A exclusivo (hora UTC)")
    start_b: HourStart = Field(default=13, title="Início B (hora UTC)")
    end_b: HourEnd = Field(default=21, title="Fim B exclusivo (hora UTC)")

    @model_validator(mode="after")
    def nonempty(self):
        if self.start_a == self.end_a or self.start_b == self.end_b:
            raise ValueError("As sessões devem ter duração positiva.")
        return self


class AverageCross:
    def __init__(self, p):
        self.fast, self.slow, self.previous = Rolling(p.fast), Rolling(p.slow), None

    def update(self, c):
        fast, slow = self.fast.update(c.close), self.slow.update(c.close)
        crossing = None
        if fast is not None and slow is not None:
            difference = fast - slow
            crossing = D(0)
            if self.previous is not None:
                if difference > 0 and self.previous <= 0:
                    crossing = D(1)
                elif difference < 0 and self.previous >= 0:
                    crossing = D(-1)
            self.previous = difference
        return dict(fast=fast, slow=slow, crossing=crossing)


class AverageRibbon:
    def __init__(self, p):
        self.nodes = [Rolling(n) for n in (p.short, p.medium, p.long, p.longest)]

    def update(self, c):
        return dict(
            zip(("short", "medium", "long", "longest"), (n.update(c.close) for n in self.nodes))
        )


class RegressionChannel:
    def __init__(self, p):
        self.rows, self.period, self.factor = deque(maxlen=p.period), p.period, D(p.multiplier)
        self.xmean = D(p.period - 1) / 2
        self.xvariance = D(p.period) * (p.period * p.period - 1) / 12

    def update(self, c):
        self.rows.append(c.close)
        if len(self.rows) < self.period:
            return dict(mean=None, upper=None, lower=None)
        mean = sum(self.rows) / self.period
        slope = (
            sum((D(i) - self.xmean) * (value - mean) for i, value in enumerate(self.rows))
            / self.xvariance
        )
        residuals = [
            value - (mean + slope * (D(i) - self.xmean)) for i, value in enumerate(self.rows)
        ]
        deviation = (sum(value * value for value in residuals) / self.period).sqrt()
        endpoint = mean + slope * self.xmean
        return dict(
            mean=endpoint,
            upper=endpoint + self.factor * deviation,
            lower=endpoint - self.factor * deviation,
        )


class WilliamsFractal:
    def __init__(self, p):
        # The shared pivot kernel preserves tie and confirmation-time policies.
        from .extended import PivotParameters

        self.node = Pivots(PivotParameters(left=p.wing, right=p.wing))

    def update(self, c):
        return self.node.update(c)


class RelativeVolumeTime:
    def __init__(self, p):
        self.clock, self.histories, self.days, self.mode = UniformClock(), {}, p.days, p.mode
        self.day, self.total, self.complete_prefix = None, D(0), False

    def update(self, c):
        self.clock.update(c)
        day, offset = divmod(c.open_time_ms, DAY_MS)
        if day != self.day:
            self.day, self.total, self.complete_prefix = day, D(0), offset == 0
        self.total += c.base_volume
        history = self.histories.setdefault(offset, deque(maxlen=self.days))
        observed = c.base_volume if self.mode == "regular" else self.total
        comparable = self.mode == "regular" or self.complete_prefix
        average = sum(history) / len(history) if history else None
        value = observed / average if comparable and average else None
        # A slot occurs once per UTC day; append only after evaluating the ratio.
        if comparable:
            history.append(observed)
        return {"value": value}


class UTCSessions:
    def __init__(self, p):
        self.clock, self.windows = UniformClock(), ((p.start_a, p.end_a), (p.start_b, p.end_b))

    def update(self, c):
        self.clock.update(c)
        offset = c.open_time_ms % DAY_MS
        values = []
        for start, end in self.windows:
            start, end = start * 3600000, end * 3600000
            active = start <= offset < end if start < end else offset >= start or offset < end
            values.append(D(int(active)))
        return dict(zip(("active_a", "active_b"), values))
