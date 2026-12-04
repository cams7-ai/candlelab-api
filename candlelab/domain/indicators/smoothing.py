"""Incremental indicator primitives; historical numerical policies are preserved."""

from collections import deque
from decimal import Decimal


class Wilder:
    def __init__(self, period):
        self.period, self.count, self.total, self.value = period, 0, Decimal(0), None

    def update(self, value):
        self.count += 1
        if self.value is None:
            self.total += value
            if self.count == self.period:
                self.value = self.total / self.period
        else:
            self.value = (self.value * (self.period - 1) + value) / self.period
        return self.value


class MovingAverage:
    def __init__(self, window, exponential=False):
        self.window = window
        self.exponential = exponential
        self.history = deque()
        self.total = Decimal(0)
        self.value = None

    def update(self, close):
        if self.exponential and self.value is not None:
            alpha = Decimal(2) / (self.window + 1)
            self.value = alpha * close + (1 - alpha) * self.value
        else:
            self.history.append(close)
            self.total += close
            if len(self.history) > self.window:
                self.total -= self.history.popleft()
            if len(self.history) == self.window:
                self.value = self.total / self.window
        return self.value
