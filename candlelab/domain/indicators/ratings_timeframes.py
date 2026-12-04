"""Confirmed UTC timeframe aggregation sharing the versioned 26-vote calculator."""

import json
from dataclasses import replace
from decimal import Decimal as D
from pydantic import Field, field_validator
from candlelab.domain.strategy_types import Parameters
from candlelab.domain.errors import invalid
from .full_ratings import FullRatings, RatingsParameters
from .calendar_variants import calendar_bounds
from .session_components import UniformClock

TIMEFRAMES = {
    "5m": 300000,
    "15m": 900000,
    "1h": 3600000,
    "4h": 14400000,
    "1d": 86400000,
    "1w": 604800000,
    "1M": None,
}
METRICS = ("rating", "ma_rating", "oscillator_rating", "closed_at_ms")


def output_name(timeframe, metric):
    return f"tf_{timeframe}_{metric}"


class TimeframeRatingsParameters(Parameters):
    timeframes_json: str = Field(
        default='["1h","4h","1d"]',
        max_length=100,
        title="Timeframes simultâneos (JSON)",
        json_schema_extra={"contentMediaType": "application/json"},
    )

    @field_validator("timeframes_json")
    @classmethod
    def frames(cls, value):
        frames = json.loads(value)
        if (
            not isinstance(frames, list)
            or not 1 <= len(frames) <= 7
            or any(not isinstance(f, str) or f not in TIMEFRAMES for f in frames)
            or len(set(frames)) != len(frames)
        ):
            raise ValueError("Selecione 1–7 timeframes distintos: 5m, 15m, 1h, 4h, 1d, 1w, 1M.")
        return json.dumps([f for f in TIMEFRAMES if f in frames], separators=(",", ":"))


def bounds(stamp, timeframe):
    if timeframe in {"1w", "1M"}:
        return calendar_bounds(stamp, "week" if timeframe == "1w" else "month")
    duration = TIMEFRAMES[timeframe]
    start = stamp // duration * duration
    return start, start + duration


class ConfirmedTimeframe:
    def __init__(self, timeframe):
        self.timeframe = timeframe
        self.calculator = FullRatings(RatingsParameters())
        self.current = None
        self.complete = False
        self.last = dict.fromkeys(METRICS)

    def update(self, c):
        start, end = bounds(c.open_time_ms, self.timeframe)
        duration = c.close_time_ms - c.open_time_ms + 1
        if duration > end - start or c.close_time_ms >= end or (end - start) % duration:
            raise invalid(
                "timeframes_json",
                "O timeframe deve ser maior ou igual ao principal e alinhado ao calendário UTC.",
            )
        if self.current is None or self.current.open_time_ms != start:
            self.current = replace(c, open_time_ms=start, close_time_ms=end - 1)
            self.complete = c.open_time_ms == start
        else:
            old = self.current
            self.current = replace(
                old,
                high=max(old.high, c.high),
                low=min(old.low, c.low),
                close=c.close,
                base_volume=old.base_volume + c.base_volume,
                quote_volume=old.quote_volume + c.quote_volume,
                trade_count=old.trade_count + c.trade_count,
                taker_base_volume=old.taker_base_volume + c.taker_base_volume,
                taker_quote_volume=old.taker_quote_volume + c.taker_quote_volume,
            )
        if c.close_time_ms == end - 1 and self.complete:
            result = self.calculator.update(self.current)
            self.last = {name: result[name] for name in METRICS if name != "closed_at_ms"}
            self.last["closed_at_ms"] = D(end - 1)
        return self.last


class TimeframeRatings:
    def __init__(self, p):
        self.clock = UniformClock()
        self.frames = {f: ConfirmedTimeframe(f) for f in json.loads(p.timeframes_json)}

    def update(self, c):
        self.clock.update(c)
        result = {output_name(f, name): None for f in TIMEFRAMES for name in METRICS}
        for f, calculator in self.frames.items():
            result.update(
                {output_name(f, name): value for name, value in calculator.update(c).items()}
            )
        return result


def register_timeframe_ratings(registry, spec):
    from .factories import decimal_factory

    registry["TECHNICAL_RATINGS_MTF@1"] = spec(
        "Technical Ratings — tabela por timeframes UTC",
        TimeframeRatingsParameters,
        decimal_factory(TimeframeRatings),
        tuple(output_name(f, name) for f in TIMEFRAMES for name in METRICS),
        "continuous_ohlcv",
        "CONFIRMED_UTC_BARS_ONLY_FULL_PERIOD_NO_FUTURE_CARRY_LAST_CLOSED_RATINGS_V2",
    )


def timeframe_ratings_presentation(indicator_id, output, key):
    if indicator_id != "TECHNICAL_RATINGS_MTF@1":
        return None
    from candlelab.domain.series import SeriesDescriptor

    timestamp = output.endswith("closed_at_ms")
    return SeriesDescriptor(
        label=f"{key} · {output}",
        unit="timestamp_ms" if timestamp else "rating",
        pane=key + "_" + output.split("_")[1],
        bounds=None if timestamp else (-1, 1),
    ).model_dump(mode="json")
