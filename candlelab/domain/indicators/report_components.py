"""Causal DMI, unshifted Ichimoku and the report's 15-MA rating group."""

from collections import deque
from decimal import Decimal as D

from pydantic import model_validator

from candlelab.domain.strategy_types import Parameters, Window
from .extended import Channel, FirstEMA, Hull, VolumeWeighted, TrueRange
from .smoothing import MovingAverage, Wilder
from .kernels import WilderKernel, directional_movements, directional_index


class DMIPeriod(Parameters):
    period: Window = 14


class ContiguousWilder(WilderKernel):
    """Undefined inputs reset the seed; require a full contiguous valid window."""

    def __init__(self, period):
        super().__init__(period, reset_missing=True)


class DMI:
    def __init__(self, period):
        self.atr, self.plus, self.minus = TrueRange(period), Wilder(period), Wilder(period)
        self.adx = ContiguousWilder(period)
        self.previous = None

    def update(self, c):
        up, down = directional_movements(c, self.previous)
        self.previous = c
        atr = self.atr.update(c)["value"]
        plus = self.plus.update(up)
        minus = self.minus.update(down)
        pdi = 100 * plus / atr if atr else None
        mdi = 100 * minus / atr if atr else None
        dx = directional_index(plus, minus, require_ready=True)
        return dict(plus_di=pdi, minus_di=mdi, adx=self.adx.update(dx), atr=atr)


class IchimokuParameters(Parameters):
    conversion: Window = 9
    base: Window = 26
    span: Window = 52

    @model_validator(mode="after")
    def ordered(self):
        if not self.conversion < self.base < self.span:
            raise ValueError("Exija conversion < base < span.")
        return self


class Ichimoku:
    def __init__(self, p):
        self.channels = [Channel(v) for v in (p.conversion, p.base, p.span)]

    def update(self, c):
        points = [node.update(c) for node in self.channels]
        conversion, base, span_b = [
            (r["upper"] + r["lower"]) / 2 if r["upper"] is not None else None for r in points
        ]
        return dict(
            conversion=conversion,
            base=base,
            span_a=(conversion + base) / 2 if base is not None else None,
            span_b=span_b,
        )


class TechnicalRating:
    def __init__(self, cloud_displacement=0):
        self.cloud_displacement = cloud_displacement
        self.cloud_history = deque(maxlen=cloud_displacement + 1)
        self.averages = [
            (f"{kind}{period}", MovingAverage(period) if kind == "sma" else FirstEMA(period))
            for period in (10, 20, 30, 50, 100, 200)
            for kind in ("sma", "ema")
        ]
        self.hull, self.vwma, self.ichimoku = (
            Hull(9),
            VolumeWeighted(20),
            Ichimoku(IchimokuParameters()),
        )

    def update(self, c):
        result = {}
        for name, calculator in self.averages:
            value = calculator.update(c.close)
            result[name + "_vote"] = (
                D((c.close > value) - (c.close < value)) if value is not None else None
            )
        for name, value in (
            ("hma9", self.hull.update(c)["value"]),
            ("vwma20", self.vwma.update(c)["value"]),
        ):
            result[name + "_vote"] = (
                D((c.close > value) - (c.close < value)) if value is not None else None
            )
        cloud = self.ichimoku.update(c)
        cv, bs = cloud["conversion"], cloud["base"]
        self.cloud_history.append(cloud)
        projected = (
            self.cloud_history[0] if len(self.cloud_history) > self.cloud_displacement else {}
        )
        sa, sb = projected.get("span_a"), projected.get("span_b")
        vote = None
        if sb is not None:
            vote = (
                D(1)
                if sa > sb and bs > sa and cv > bs and c.close > cv
                else D(-1)
                if sa < sb and bs < sa and cv < bs and c.close < cv
                else D(0)
            )
        result["ichimoku_vote"] = vote
        result["rating"] = (
            sum(result.values()) / 15 if all(v is not None for v in result.values()) else None
        )
        return result


def register_report_components(registry, spec):
    registry.update(
        {
            "DMI@1": spec(
                "DMI e ADX — primeiro TR incluído",
                DMIPeriod,
                lambda p: DMI(p.period),
                ("plus_di", "minus_di", "adx", "atr"),
                "ohlc",
                "FIRST_TR_DM_ZERO_WILDER_NULL_DENOMINATOR_RESEED",
            ),
            "ICHIMOKU@1": spec(
                "Ichimoku — valores causais sem deslocamento gráfico",
                IchimokuParameters,
                Ichimoku,
                ("conversion", "base", "span_a", "span_b"),
                "high_low",
                "CURRENT_ROLLING_MIDPOINTS_NO_VISUAL_SHIFT",
            ),
        }
    )
