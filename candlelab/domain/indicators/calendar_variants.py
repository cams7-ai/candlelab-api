"""Explicit calendar/source variants; historical report-adapted contracts stay intact."""

from datetime import datetime, timezone
from decimal import Decimal as D
from typing import Literal
from pydantic import Field, model_validator
from candlelab.domain.strategy_types import Parameters
from .session_components import UniformClock
from .context_components import RibbonParameters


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
                h, low_, close, open_ = (
                    previous["high"],
                    previous["low"],
                    previous["close"],
                    previous["open"],
                )
                spread = h - low_
                method = self.p.method
                pivot = (h + low_ + close) / 3
                r1 = 2 * pivot - low_
                s1 = 2 * pivot - h
                r2 = pivot + spread
                s2 = pivot - spread
                r3 = h + 2 * (pivot - low_)
                s3 = low_ - 2 * (h - pivot)
                r4 = r5 = s4 = s5 = None
                if method == "fibonacci":
                    r1 = pivot + D(".382") * spread
                    s1 = pivot - D(".382") * spread
                    r2 = pivot + D(".618") * spread
                    s2 = pivot - D(".618") * spread
                    r3 = pivot + spread
                    s3 = pivot - spread
                elif method == "woodie":
                    pivot = (h + low_ + 2 * c.open) / 4
                    r1 = 2 * pivot - low_
                    s1 = 2 * pivot - h
                    r2 = pivot + spread
                    s2 = pivot - spread
                    r3 = h + 2 * (pivot - low_)
                    s3 = low_ - 2 * (h - pivot)
                    r4 = r3 + spread
                    s4 = s3 - spread
                elif method == "classic":
                    r3 = pivot + 2 * spread
                    s3 = pivot - 2 * spread
                    r4 = pivot + 3 * spread
                    s4 = pivot - 3 * spread
                elif method == "dm":
                    x = (
                        h + 2 * low_ + close
                        if close < open_
                        else 2 * h + low_ + close
                        if close > open_
                        else h + low_ + 2 * close
                    )
                    pivot = x / 4
                    r1 = x / 2 - low_
                    s1 = x / 2 - h
                    r2 = s2 = r3 = s3 = None
                elif method == "camarilla":
                    r1 = close + spread * D("1.1") / 12
                    s1 = close - spread * D("1.1") / 12
                    r2 = close + spread * D("1.1") / 6
                    s2 = close - spread * D("1.1") / 6
                    r3 = close + spread * D("1.1") / 4
                    s3 = close - spread * D("1.1") / 4
                    r4 = close + spread * D("1.1") / 2
                    s4 = close - spread * D("1.1") / 2
                    r5 = h / low_ * close if low_ else None
                    s5 = 2 * close - r5 if r5 is not None else None
                elif method == "traditional":
                    r4 = r3 + (r2 - r1)
                    s4 = s3 - (s1 - s2)
                    r5 = r4 + (r2 - r1)
                    s5 = s4 - (s1 - s2)
                self.outputs = dict(
                    pivot=pivot,
                    r1=r1,
                    r2=r2,
                    r3=r3,
                    r4=r4,
                    r5=r5,
                    s1=s1,
                    s2=s2,
                    s3=s3,
                    s4=s4,
                    s5=s5,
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
    def __init__(self, p, weighted=True):
        self.p = p
        self.weighted = weighted
        self.clock = UniformClock()
        self.period = None
        self.high = self.low = None
        self.weight = self.total = self.squares = D(0)

    def update(self, c):
        self.clock.update(c)
        if self.p.anchor_time_ms is not None and c.open_time_ms < self.p.anchor_time_ms:
            return dict(value=None, upper=None, lower=None)
        stamp = (
            calendar_bounds(c.open_time_ms, self.p.anchor)[0]
            if self.p.anchor in {"day", "week", "month", "quarter", "year"}
            else 0
        )
        reset = (
            self.period != stamp
            or self.p.anchor == "new_high"
            and (self.high is None or c.high > self.high)
            or self.p.anchor == "new_low"
            and (self.low is None or c.low < self.low)
        )
        if reset:
            self.weight = self.total = self.squares = D(0)
        self.period = stamp
        self.high = c.high if self.high is None else max(self.high, c.high)
        self.low = c.low if self.low is None else min(self.low, c.low)
        value = {
            "close": c.close,
            "hl2": (c.high + c.low) / 2,
            "hlc3": (c.high + c.low + c.close) / 3,
            "ohlc4": (c.open + c.high + c.low + c.close) / 4,
        }[self.p.source]
        weight = c.base_volume if self.weighted else D(c.close_time_ms - c.open_time_ms + 1)
        self.weight += weight
        self.total += value * weight
        self.squares += value * value * weight
        if not self.weight:
            return dict(value=None, upper=None, lower=None)
        mean = self.total / self.weight
        deviation = max(D(0), self.squares / self.weight - mean * mean).sqrt() * D(
            self.p.deviations
        )
        return dict(value=mean, upper=mean + deviation, lower=mean - deviation)


class RibbonVariantParameters(RibbonParameters):
    average_type: Literal["sma", "ema", "wma", "smma", "vwma"] = "sma"


class RibbonVariant:
    def __init__(self, p):
        from .runtime import IndicatorGraph

        self.graph = IndicatorGraph()
        identifier = {
            "sma": "SMA@1",
            "ema": "EMA@2",
            "wma": "WMA@1",
            "smma": "SMMA@1",
            "vwma": "VWMA@1",
        }[p.average_type]
        self.readers = {
            key: self.graph.prepare(identifier, {"period": getattr(p, key)})
            for key in ["short", "medium", "long", "longest"]
        }

    def update(self, c):
        return {key: reader(c)["value"] for key, reader in self.readers.items()}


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
        ("ANCHORED_VWAP@2", "VWAP — fonte e âncora configuráveis", True),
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
    if indicator_id not in {"PIVOTS_STANDARD@2", "ANCHORED_VWAP@2", "TWAP@2", "MA_RIBBON@2"}:
        return None
    from candlelab.domain.series import SeriesDescriptor

    return SeriesDescriptor(label=f"{key} · {output}", unit="price", pane="price").model_dump(
        mode="json"
    )
