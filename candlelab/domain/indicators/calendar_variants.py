"""Explicit calendar/source variants; historical report-adapted contracts stay intact."""

from datetime import datetime, timezone
from decimal import Decimal as D
from typing import Literal
from pydantic import Field, model_validator
from candlelab.domain.strategy_types import Parameters
from .session_components import UniformClock
from .context_components import RibbonParameters
from .average_calculations import CumulativeAverage, Ribbon, candle_source
from .pivot_calculations import calendar_pivot_levels


def calendar_bounds(stamp, period):
    date = datetime.fromtimestamp(stamp / 1000, timezone.utc)
    day = stamp // 86400000
    if period == "day":
        return day * 86400000, (day + 1) * 86400000
    if period == "week":
        start = (day + 3) // 7 * 7 - 3
        return start * 86400000, (start + 7) * 86400000
    month = (
        0
        if period == "year"
        else (date.month - 1) // 3 * 3
        if period == "quarter"
        else date.month - 1
    )
    step = 12 if period == "year" else 3 if period == "quarter" else 1
    start = int(datetime(date.year, month + 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    year = date.year + (month + step) // 12
    end_month = (month + step) % 12 + 1
    return start, int(datetime(year, end_month, 1, tzinfo=timezone.utc).timestamp() * 1000)


class StandardPivotParameters(Parameters):
    method: Literal["traditional", "fibonacci", "woodie", "classic", "dm", "camarilla"] = (
        "traditional"
    )
    period: Literal["day", "week", "month", "quarter", "year"] = "day"


class CalendarPivots:
    def __init__(self, p):
        self.p = p
        self.clock = UniformClock()
        self.start = self.end = None
        self.previous = None
        self.current = None
        self.outputs = dict.fromkeys(
            ("pivot", *(f"r{i}" for i in range(1, 6)), *(f"s{i}" for i in range(1, 6)))
        )

    def update(self, c):
        self.clock.update(c)
        start, end = calendar_bounds(c.open_time_ms, self.p.period)
        if start != self.start:
            previous = (
                self.current
                if self.current
                and self.current["first"] == self.start
                and self.current["last"] == self.end - 1
                else None
            )
            self.outputs = dict.fromkeys(self.outputs)
            if previous:
                self.outputs = calendar_pivot_levels(
                    previous["high"],
                    previous["low"],
                    previous["close"],
                    previous["open"],
                    c.open,
                    self.p.method,
                )
            self.start, self.end = start, end
            self.current = dict(
                first=c.open_time_ms,
                last=c.close_time_ms,
                open=c.open,
                high=c.high,
                low=c.low,
                close=c.close,
            )
        else:
            self.current.update(
                last=c.close_time_ms,
                high=max(self.current["high"], c.high),
                low=min(self.current["low"], c.low),
                close=c.close,
            )
        return dict(self.outputs)


class AnchoredAverageParameters(Parameters):
    anchor: Literal["dataset", "day", "week", "month", "quarter", "year", "new_high", "new_low"] = (
        "day"
    )
    source: Literal["close", "hl2", "hlc3", "ohlc4"] = "hlc3"
    anchor_time_ms: int = Field(default=0, ge=0, strict=True, title="Âncora UTC ms opcional")
    deviations: str = Field(default="2", pattern=r"^\d+(?:\.\d{1,12})?$", max_length=30)

    @model_validator(mode="after")
    def valid(self):
        if not 0 <= D(self.deviations) <= 10:
            raise ValueError("Exija desvios de 0 a 10.")
        return self


class AnchoredAverage:
    def __init__(self, p, weighted=True, *, validate_clock=True, unit_weights=False):
        self.p = p
        self.weighted = weighted
        self.unit_weights = unit_weights
        self.validate_clock = validate_clock
        self.clock = UniformClock()
        self.period = None
        self.high = self.low = None
        self.average = CumulativeAverage(variance=True)

    def update(self, c):
        if self.validate_clock:
            self.clock.update(c)
        if self.p.anchor_time_ms is not None and c.open_time_ms < self.p.anchor_time_ms:
            return dict(value=None, upper=None, lower=None)
        stamp = self.period_stamp(c)
        reset = (
            self.period != stamp
            or self.p.anchor == "new_high"
            and (self.high is None or c.high > self.high)
            or self.p.anchor == "new_low"
            and (self.low is None or c.low < self.low)
        )
        if reset:
            self.average.reset()
        self.period = stamp
        self.high = c.high if self.high is None else max(self.high, c.high)
        self.low = c.low if self.low is None else min(self.low, c.low)
        value = candle_source(c, self.p.source)
        weight = c.base_volume if self.weighted else D(c.close_time_ms - c.open_time_ms + 1)
        mean = self.average.update(value, None if self.unit_weights else weight)
        return self.average.bands(mean, D(self.p.deviations))

    def period_stamp(self, c):
        return (
            calendar_bounds(c.open_time_ms, self.p.anchor)[0]
            if self.p.anchor in {"day", "week", "month", "quarter", "year"}
            else 0
        )


class RibbonVariantParameters(RibbonParameters):
    average_type: Literal["sma", "ema", "wma", "smma", "vwma"] = "sma"


class RibbonVariant(Ribbon):
    def __init__(self, p, *, legacy_sma=False):
        super().__init__(p, p.average_type, legacy_sma=legacy_sma)


def register_calendar_variants(registry, spec):
    from .factories import decimal_factory

    registry["PIVOTS_STANDARD@2"] = spec(
        "Pivôs — seis métodos e calendário UTC",
        StandardPivotParameters,
        decimal_factory(CalendarPivots),
        ("pivot", *(f"r{i}" for i in range(1, 6)), *(f"s{i}" for i in range(1, 6))),
        "previous_complete_calendar_ohlc_current_open_for_woodie",
        "UTC_DAY_WEEK_MONTH_QUARTER_YEAR_NO_INCOMPLETE_PREVIOUS_PERIOD",
    )
    for key, name, weighted in [
        ("TWAP@2", "TWAP — fonte e âncora configuráveis", False),
    ]:
        registry[key] = spec(
            name,
            AnchoredAverageParameters,
            decimal_factory(lambda p, weighted=weighted: AnchoredAverage(p, weighted)),
            ("value", "upper", "lower"),
            "ohlcv_time",
            "EXPLICIT_UTC_OR_DATASET_OR_CAUSAL_NEW_EXTREME_WEIGHTED_POPULATION_BANDS",
        )
    registry["MA_RIBBON@2"] = spec(
        "Ribbon — cinco tipos de média",
        RibbonVariantParameters,
        decimal_factory(RibbonVariant),
        ("short", "medium", "long", "longest"),
        "ohlcv",
        "FOUR_ORDERED_WINDOWS_SHARED_VERSIONED_MA_KERNELS",
    )


def calendar_variants_presentation(indicator_id, output, key):
    if indicator_id not in {
        "PIVOTS_STANDARD@2",
        "ANCHORED_VWAP@2",
        "ANCHORED_VWAP@3",
        "TWAP@2",
        "MA_RIBBON@2",
    }:
        return None
    from candlelab.domain.series import SeriesDescriptor

    return SeriesDescriptor(label=f"{key} · {output}", unit="price", pane="price").model_dump(
        mode="json"
    )
