"""Minute-candle direction estimates published only on complete aggregate closes."""

from decimal import Decimal as D
from typing import Literal
from pydantic import Field, field_validator
from candlelab.domain.errors import invalid
from candlelab.domain.strategy_types import Parameters
from .session_components import UniformClock, DAY_MS

MINUTE_MS = 60000


class IntrabarParameters(Parameters):
    aggregate_minutes: Literal[5, 60] = Field(default=60, title="Duração agregada (minutos)")

    @field_validator("aggregate_minutes", mode="before")
    @classmethod
    def strict_minutes(cls, value):
        if type(value) is not int:
            raise ValueError("Use inteiro 5 ou 60 para a duração agregada.")
        return value


class MinuteAggregation:
    def __init__(self, minutes):
        self.clock, self.minutes, self.span = UniformClock(), minutes, minutes * MINUTE_MS
        self.previous, self.direction = None, 1
        self.day, self.full_day_prefix, self.running = None, False, D(0)
        self.bucket, self.first, self.count = None, None, 0
        self.up = self.down = self.delta = self.high = self.low = D(0)

    def update(self, c):
        if c.close_time_ms - c.open_time_ms + 1 != MINUTE_MS:
            raise invalid(
                "interval",
                "Este indicador exige candles completos de 1m; volume por agressor não substitui intrabarras.",
            )
        self.clock.update(c)
        day = c.open_time_ms // DAY_MS
        if day != self.day:
            self.day, self.full_day_prefix, self.running = day, c.open_time_ms % DAY_MS == 0, D(0)
        bucket = c.open_time_ms // self.span
        if bucket != self.bucket:
            self.bucket, self.first, self.count = bucket, c.open_time_ms, 0
            self.up = self.down = self.delta = self.high = self.low = D(0)
        # Up/Down doji: equal to the previous close is up. First doji also starts up.
        upward = c.close > c.open or (
            c.close == c.open and (self.previous is None or c.close >= self.previous)
        )
        # Delta doji: use previous close, carrying the last polarity on an exact tie.
        if c.close > c.open:
            self.direction = 1
        elif c.close < c.open:
            self.direction = -1
        elif self.previous is not None and c.close > self.previous:
            self.direction = 1
        elif self.previous is not None and c.close < self.previous:
            self.direction = -1
        self.previous = c.close
        if upward:
            self.up += c.base_volume
        else:
            self.down += c.base_volume
        self.delta += c.base_volume * self.direction
        self.high, self.low = max(self.high, self.delta), min(self.low, self.delta)
        self.count += 1
        complete = (
            self.first == bucket * self.span
            and self.count == self.minutes
            and c.close_time_ms == (bucket + 1) * self.span - 1
        )
        if not complete:
            return None
        cvd_open = self.running
        self.running += self.delta
        return dict(
            up=self.up,
            down=-self.down,
            delta_open=D(0),
            delta_high=self.high,
            delta_low=self.low,
            delta_close=self.delta,
            cvd_open=cvd_open,
            cvd_high=cvd_open + self.high,
            cvd_low=cvd_open + self.low,
            cvd_close=self.running,
            bar_open_time_ms=D(bucket * self.span),
            full_day_prefix=self.full_day_prefix,
        )


class IntrabarVolume:
    def __init__(self, p, kind):
        self.aggregate, self.kind = MinuteAggregation(p.aggregate_minutes), kind
        self.outputs = (
            ("up", "down", "bar_open_time_ms")
            if kind == "up_down"
            else ("open", "high", "low", "close", "bar_open_time_ms")
        )

    def update(self, c):
        result = self.aggregate.update(c)
        if result is None or self.kind == "cvd" and not result["full_day_prefix"]:
            return dict.fromkeys(self.outputs)
        if self.kind == "up_down":
            return {k: result[k] for k in self.outputs}
        return {
            k: result["bar_open_time_ms"] if k == "bar_open_time_ms" else result[f"{self.kind}_{k}"]
            for k in self.outputs
        }
