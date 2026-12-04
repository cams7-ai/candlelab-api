"""Causal UTC sessions and dataset-anchored averages; no future daily OHLC."""

from collections import deque
from dataclasses import dataclass
from decimal import Decimal as D
from candlelab.domain.errors import invalid

DAY_MS = 86400000


class UniformClock:
    def __init__(self):
        self.step = self.previous = None

    def update(self, c):
        step = c.close_time_ms - c.open_time_ms + 1
        if (
            step <= 0
            or DAY_MS % step
            or c.open_time_ms % step
            or (
                self.step is not None
                and (step != self.step or c.open_time_ms != self.previous + self.step)
            )
        ):
            raise invalid(
                "interval", "O cálculo exige candles contíguos, uniformes e alinhados à grade UTC."
            )
        self.step, self.previous = step, c.open_time_ms


@dataclass(frozen=True)
class CompletedDay:
    day: int
    high: D
    low: D
    close: D


class UTCSession:
    def __init__(self):
        self.clock = UniformClock()
        self.day = self.first = self.last = None
        self.count = 0
        self.high = self.low = self.close = None

    def update(self, c):
        self.clock.update(c)
        day = c.open_time_ms // DAY_MS
        changed = day != self.day
        completed = None
        if changed:
            if (
                self.day is not None
                and self.first == self.day * DAY_MS
                and self.last.close_time_ms == (self.day + 1) * DAY_MS - 1
                and self.count == DAY_MS // self.clock.step
            ):
                completed = CompletedDay(self.day, self.high, self.low, self.close)
            self.day, self.first, self.count = day, c.open_time_ms, 0
            self.high, self.low = c.high, c.low
        self.high, self.low, self.close = max(self.high, c.high), min(self.low, c.low), c.close
        self.count += 1
        self.last = c
        return changed, completed


class DailyADR:
    def __init__(self, days):
        self.session, self.ranges, self.days = UTCSession(), deque(maxlen=days), days

    def update(self, c):
        _, completed = self.session.update(c)
        if completed is not None:
            self.ranges.append(completed.high - completed.low)
        return {"value": sum(self.ranges) / self.days if len(self.ranges) == self.days else None}


class TraditionalPivots:
    def __init__(self):
        self.session, self.levels = UTCSession(), dict(pivot=None, r1=None, s1=None)

    def update(self, c):
        changed, completed = self.session.update(c)
        if changed:
            if completed is None:
                self.levels = dict(pivot=None, r1=None, s1=None)
            else:
                pivot = (completed.high + completed.low + completed.close) / 3
                self.levels = dict(
                    pivot=pivot, r1=2 * pivot - completed.low, s1=2 * pivot - completed.high
                )
        return dict(self.levels)


class DailyTWAP:
    def __init__(self):
        self.session, self.total = UTCSession(), D(0)

    def update(self, c):
        changed, _ = self.session.update(c)
        if changed:
            self.total = D(0)
        self.total += (c.open + c.high + c.low + c.close) / 4
        return {"value": self.total / self.session.count}


class DevelopingPivot:
    def __init__(self):
        self.session = UTCSession()

    def update(self, c):
        self.session.update(c)
        return {"value": (self.session.high + self.session.low + c.close) / 3}


class WeightedPrice:
    def __init__(self):
        self.reset()

    def reset(self):
        self.total, self.volume = D(0), D(0)

    def update(self, c):
        self.total += (c.high + c.low + c.close) / 3 * c.base_volume
        self.volume += c.base_volume
        return {"value": self.total / self.volume if self.volume else None}


class PeriodicVWAP:
    def __init__(self, days):
        self.clock, self.average, self.days, self.origin, self.bucket = (
            UniformClock(),
            WeightedPrice(),
            days,
            None,
            None,
        )

    def update(self, c):
        self.clock.update(c)
        if self.origin is None:
            self.origin = c.open_time_ms
        bucket = (c.open_time_ms - self.origin) // (self.days * DAY_MS)
        if bucket != self.bucket:
            self.average.reset()
            self.bucket = bucket
        return self.average.update(c)
