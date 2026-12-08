"""Calendar statistics available only after the final candle of a complete UTC month."""

from .kernels import percentage_change

from calendar import monthrange
from datetime import datetime, timezone
from decimal import Decimal as D
from typing import Annotated
from pydantic import Field, StrictInt
from candlelab.domain.errors import invalid
from candlelab.domain.strategy_types import Parameters
from .session_components import DAY_MS


class SeasonalityParameters(Parameters):
    month: Annotated[StrictInt, Field(ge=1, le=12, title="Mês UTC (1 a 12)")] = 1


class UTCMonthReturn:
    def __init__(self):
        self.tag = self.previous = self.step = None
        self.complete = False
        self.open = None

    def update(self, c):
        step = c.close_time_ms - c.open_time_ms + 1
        if (
            step <= 0
            or DAY_MS % step
            or c.open_time_ms % step
            or (self.step is not None and step != self.step)
            or (self.previous is not None and c.open_time_ms <= self.previous)
        ):
            raise invalid(
                "interval",
                "Sazonalidade exige candles uniformes, ordenados e alinhados à grade UTC.",
            )
        dt = datetime.fromtimestamp(c.open_time_ms // 1000, timezone.utc)
        tag = (dt.year, dt.month)
        start = int(datetime(dt.year, dt.month, 1, tzinfo=timezone.utc).timestamp()) * 1000
        end = start + monthrange(dt.year, dt.month)[1] * DAY_MS
        if tag != self.tag:
            self.tag, self.open = tag, c.open
            self.complete = c.open_time_ms == start
        elif c.open_time_ms != self.previous + step:
            self.complete = False
        self.previous, self.step = c.open_time_ms, step
        if self.complete and c.close_time_ms + 1 == end:
            return dt.month, start, percentage_change(c.close, self.open, factor_first=False)
        return None


class MonthStatistics:
    def __init__(self):
        self.count = 0
        self.mean = self.m2 = D(0)
        self.last_return = self.last_month_time = self.stddev = None

    def add(self, start, value):
        self.count += 1
        delta = value - self.mean
        self.mean += delta / self.count
        self.m2 += delta * (value - self.mean)
        self.stddev = (max(D(0), self.m2) / (self.count - 1)).sqrt() if self.count > 1 else None
        self.last_return, self.last_month_time = value, D(start)

    def values(self):
        return dict(
            mean_return_pct=self.mean if self.count else None,
            stddev_sample_pct=self.stddev,
            sample_count=D(self.count),
            last_return_pct=self.last_return,
            last_month_time_ms=self.last_month_time,
        )


class MonthlySeasonality:
    def __init__(self, p):
        self.month, self.period, self.statistics = p.month, UTCMonthReturn(), MonthStatistics()

    def update(self, c):
        completed = self.period.update(c)
        if completed is not None and completed[0] == self.month:
            self.statistics.add(completed[1], completed[2])
        return self.statistics.values()


CALENDAR_METRICS = ("mean_return_pct", "stddev_sample_pct", "sample_count")
CALENDAR_OUTPUTS = tuple(
    f"m{month:02d}_{metric}" for month in range(1, 13) for metric in CALENDAR_METRICS
)


class CalendarSeasonality:
    def __init__(self):
        self.period = UTCMonthReturn()
        self.months = [MonthStatistics() for _ in range(12)]

    def update(self, c):
        completed = self.period.update(c)
        if completed is not None:
            month, start, value = completed
            self.months[month - 1].add(start, value)
        result = {}
        for month, stats in enumerate(self.months, 1):
            values = stats.values()
            result.update({f"m{month:02d}_{metric}": values[metric] for metric in CALENDAR_METRICS})
        return result
