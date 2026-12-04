"""Incremental indicator primitives; historical numerical policies are preserved."""

from collections import deque
from decimal import Decimal
from .smoothing import Wilder


class Volatility:
    def __init__(self, period):
        self.previous = None
        self.tr, self.plus, self.minus, self.adx = [Wilder(period) for _ in range(4)]

    def update(self, candle):
        old, self.previous = self.previous, candle
        if old is None:
            return None, None
        tr = max(
            candle.high - candle.low, abs(candle.high - old.close), abs(candle.low - old.close)
        )
        up, down = candle.high - old.high, old.low - candle.low
        atr = self.tr.update(tr)
        plus = self.plus.update(max(up, Decimal(0)) if up > down else Decimal(0))
        minus = self.minus.update(max(down, Decimal(0)) if down > up else Decimal(0))
        if atr is None:
            return None, None
        # Common TR denominator cancels in DX, including flat ranges.
        dx = 100 * abs(plus - minus) / (plus + minus) if plus + minus else Decimal(0)
        return atr, self.adx.update(dx)


class Bands:
    def __init__(self, period, deviations):
        self.period, self.deviations = period, Decimal(deviations)
        self.history = deque(maxlen=period)

    def update(self, close):
        self.history.append(close)
        if len(self.history) < self.period:
            return None, None, None
        mean = sum(self.history) / self.period
        sigma = (sum((x - mean) ** 2 for x in self.history) / self.period).sqrt()
        return mean, mean - self.deviations * sigma, mean + self.deviations * sigma
