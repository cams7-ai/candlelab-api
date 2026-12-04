"""Zigzag accepted pivot state at confirmation time; never rewrite earlier observations."""

from decimal import Decimal as D
from pydantic import Field, model_validator
from candlelab.domain.numbers import decimal_input, wire
from .extended import Pivots, PivotParameters, PositiveDecimal
from .geometry_components import Anchor, AnchorParameters


class ZigzagParameters(AnchorParameters):
    minimum_reversal_pct: PositiveDecimal = Field(
        default="2",
        title="Reversão mínima (%)",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.minimum_reversal_pct = wire(
            decimal_input(self.minimum_reversal_pct, "minimum_reversal_pct")
        )
        if not 0 <= D(self.minimum_reversal_pct) <= 100:
            raise ValueError("Exija 0 <= minimum_reversal_pct <= 100.")
        return self


ZIGZAG_OUTPUTS = ("value", "previous", "high", "low", "side", "pivot_time_ms", "previous_time_ms")


class ConfirmedZigzag:
    def __init__(self, p):
        self.pivots = Pivots(PivotParameters(left=p.left, right=p.right))
        self.right, self.index, self.threshold = p.right, -1, D(p.minimum_reversal_pct)
        self.latest = self.previous = None

    def update(self, c):
        self.index += 1
        points = self.pivots.update(c)
        accepted = dict(high=None, low=None)
        # Match annex event ordering when both extrema confirm at the same time.
        for side in ("high", "low"):
            price = points[side]
            if price is None:
                continue
            candidate = Anchor(side, self.index - self.right, price, int(points["pivot_time_ms"]))
            if self.latest is None:
                self.latest = candidate
            elif side == self.latest.side:
                stronger = (
                    price > self.latest.price if side == "high" else price < self.latest.price
                )
                if not stronger:
                    continue
                self.latest = candidate
            elif abs(price - self.latest.price) * 100 >= self.threshold * self.latest.price:
                self.previous, self.latest = self.latest, candidate
            else:
                continue
            accepted[side] = price
        return dict(
            value=self.latest.price if self.latest else None,
            previous=self.previous.price if self.previous else None,
            **accepted,
            side=D(1 if self.latest.side == "high" else -1) if self.latest else None,
            pivot_time_ms=D(self.latest.time_ms) if self.latest else None,
            previous_time_ms=D(self.previous.time_ms) if self.previous else None,
        )
