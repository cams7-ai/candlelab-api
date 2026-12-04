"""Online geometric references built only from already-confirmed price pivots."""

from collections import deque
from dataclasses import dataclass
from decimal import Decimal as D
from typing import Literal
from pydantic import Field, model_validator
from candlelab.domain.numbers import decimal_input, wire
from candlelab.domain.strategy_types import Parameters, Window
from .extended import FirstEMA, TrueRange, Pivots, PivotParameters, PositiveDecimal
from .session_components import UniformClock


class AnchorParameters(Parameters):
    left: Window = Field(default=3, title="Barras à esquerda da âncora")
    right: Window = Field(default=3, title="Barras à direita para confirmação")


class TrendlineParameters(AnchorParameters):
    side: Literal["low", "high"] = Field(
        default="low",
        title="Extremos da reta",
        json_schema_extra={"x-enum-labels": {"low": "Fundos", "high": "Topos"}},
    )


class ChopZoneParameters(Parameters):
    ema_period: Window = Field(default=34, title="Período da EMA")
    atr_period: Window = Field(default=14, title="Período do ATR")
    threshold: PositiveDecimal = Field(
        default="0.1",
        title="Limiar da inclinação normalizada",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.threshold = wire(decimal_input(self.threshold, "threshold"))
        if not 0 <= D(self.threshold) <= 100:
            raise ValueError("Exija threshold em [0,100].")
        return self


class ChopZone:
    def __init__(self, p):
        self.ema, self.atr, self.threshold, self.previous = (
            FirstEMA(p.ema_period),
            TrueRange(p.atr_period),
            D(p.threshold),
            None,
        )

    def update(self, c):
        current, atr = self.ema.update(c.close), self.atr.update(c)["value"]
        value = (current - self.previous) / atr if self.previous is not None and atr else None
        self.previous = current
        zone = (
            D(1 if value > self.threshold else -1 if value < -self.threshold else 0)
            if value is not None
            else None
        )
        return dict(value=value, zone=zone)


class RangeGaps:
    def __init__(self):
        self.previous, self.clock = None, UniformClock()

    def update(self, c):
        self.clock.update(c)
        lower = upper = direction = None
        if self.previous is not None:
            direction = D(0)
            if c.low > self.previous.high:
                lower, upper, direction = self.previous.high, c.low, D(1)
            elif c.high < self.previous.low:
                lower, upper, direction = c.high, self.previous.low, D(-1)
        self.previous = c
        return dict(lower=lower, upper=upper, direction=direction)


@dataclass(frozen=True)
class Anchor:
    side: str
    index: int
    price: D
    time_ms: int


class ConfirmedAnchors:
    def __init__(self, p):
        self.pivots = Pivots(PivotParameters(left=p.left, right=p.right))
        self.right, self.index = p.right, -1
        self.alternating = deque(maxlen=3)
        self.extremes = {"high": deque(maxlen=2), "low": deque(maxlen=2)}

    def update(self, c):
        self.index += 1
        points = self.pivots.update(c)
        for side in ("high", "low"):
            if points[side] is None:
                continue
            anchor = Anchor(
                side, self.index - self.right, points[side], int(points["pivot_time_ms"])
            )
            self.extremes[side].append(anchor)
            if not self.alternating or self.alternating[-1].side != side:
                self.alternating.append(anchor)
            elif (
                anchor.price > self.alternating[-1].price
                if side == "high"
                else anchor.price < self.alternating[-1].price
            ):
                self.alternating[-1] = anchor
        return self.index


GEOMETRY_OUTPUTS = {
    "extension": ("r_1000", "r_1272", "r_1618", "a_time_ms", "b_time_ms", "c_time_ms"),
    "retracement": ("r_0382", "r_0500", "r_0618", "b_time_ms", "c_time_ms"),
    "pitchfork": ("median", "parallel_b", "parallel_c", "a_time_ms", "b_time_ms", "c_time_ms"),
    "trendline": ("value", "first_time_ms", "second_time_ms"),
}


class PivotGeometry:
    def __init__(self, p, kind):
        self.anchors, self.kind, self.side = ConfirmedAnchors(p), kind, getattr(p, "side", "low")

    def update(self, c):
        index = self.anchors.update(c)
        if self.kind == "trendline":
            points = self.anchors.extremes[self.side]
            if len(points) < 2:
                return dict.fromkeys(GEOMETRY_OUTPUTS[self.kind])
            first, second = points
            if second.index == first.index:
                return dict.fromkeys(GEOMETRY_OUTPUTS[self.kind])
            value = first.price + (second.price - first.price) * (index - first.index) / (
                second.index - first.index
            )
            return dict(
                value=value, first_time_ms=D(first.time_ms), second_time_ms=D(second.time_ms)
            )
        if len(self.anchors.alternating) < 3:
            return dict.fromkeys(GEOMETRY_OUTPUTS[self.kind])
        a, b, final = self.anchors.alternating
        times = dict(a_time_ms=D(a.time_ms), b_time_ms=D(b.time_ms), c_time_ms=D(final.time_ms))
        if self.kind == "extension":
            return dict(
                r_1000=final.price + (b.price - a.price),
                r_1272=final.price + D("1.272") * (b.price - a.price),
                r_1618=final.price + D("1.618") * (b.price - a.price),
                **times,
            )
        if self.kind == "retracement":
            return dict(
                r_0382=final.price - D(".382") * (final.price - b.price),
                r_0500=final.price - D(".5") * (final.price - b.price),
                r_0618=final.price - D(".618") * (final.price - b.price),
                b_time_ms=times["b_time_ms"],
                c_time_ms=times["c_time_ms"],
            )
        midpoint_index = D(b.index + final.index) / 2
        denominator = midpoint_index - a.index
        if not denominator:
            return dict.fromkeys(GEOMETRY_OUTPUTS[self.kind])
        slope = ((b.price + final.price) / 2 - a.price) / denominator
        return dict(
            median=a.price + slope * (index - a.index),
            parallel_b=b.price + slope * (index - b.index),
            parallel_c=final.price + slope * (index - final.index),
            **times,
        )
