"""Incremental indicator primitives; historical numerical policies are preserved."""

from decimal import Decimal
from .smoothing import MovingAverage


class RSI:
    def __init__(self, period):
        self.period = period
        self.previous = None
        self.count = 0
        self.gain = Decimal(0)
        self.loss = Decimal(0)

    def update(self, close):
        if self.previous is None:
            self.previous = close
            return None
        delta = close - self.previous
        self.previous = close
        self.count += 1
        gain, loss = max(delta, Decimal(0)), max(-delta, Decimal(0))
        if self.count <= self.period:
            self.gain += gain
            self.loss += loss
            if self.count < self.period:
                return None
            self.gain /= self.period
            self.loss /= self.period
        else:
            self.gain = (self.gain * (self.period - 1) + gain) / self.period
            self.loss = (self.loss * (self.period - 1) + loss) / self.period
        return (
            Decimal(50) if self.gain + self.loss == 0 else 100 * self.gain / (self.gain + self.loss)
        )


class MACD:
    def __init__(self):
        self.fast, self.slow, self.signal = (
            MovingAverage(12, True),
            MovingAverage(26, True),
            MovingAverage(9, True),
        )

    def update(self, close):
        fast, slow = self.fast.update(close), self.slow.update(close)
        if slow is None:
            return None, None
        macd = fast - slow
        return macd, self.signal.update(macd)
