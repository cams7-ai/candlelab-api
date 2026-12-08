"""Incremental indicator primitives; historical numerical policies are preserved."""

from decimal import Decimal
from .smoothing import Wilder
from .kernels import (
    population_deviation,
    true_range,
    directional_movements,
    directional_index,
    RollingWindow,
)


class Volatility:
    def __init__(self, period):
        self.previous = None
        self.tr, self.plus, self.minus, self.adx = [Wilder(period) for _ in range(4)]

    def update(self, candle):
        old, self.previous = self.previous, candle
        if old is None:
            return None, None
        tr = true_range(candle.high, candle.low, old.close)
        up, down = directional_movements(candle, old, clamp_zero=True)
        atr = self.tr.update(tr)
        plus = self.plus.update(up)
        minus = self.minus.update(down)
        if atr is None:
            return None, None
        # Common TR denominator cancels in DX, including flat ranges.
        dx = directional_index(plus, minus, zero=Decimal(0))
        return atr, self.adx.update(dx)


class Bands:
    def __init__(self, period, deviations):
        self.period, self.deviations = period, Decimal(deviations)
        self.mean = RollingWindow(period, skip_missing=False)
        self.history = self.mean.values

    def update(self, close):
        mean = self.mean.update(close)
        if mean is None:
            return None, None, None
        sigma = population_deviation(self.history, mean, self.period)
        return mean, mean - self.deviations * sigma, mean + self.deviations * sigma
