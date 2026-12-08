"""Shared calculations with explicit historical seed and window policies.

Running sums and window reductions deliberately retain different Decimal rounding.
The caller's Decimal context also determines when an EMA coefficient is rounded.
"""

from collections import deque
from decimal import Decimal


class RollingWindow:
    def __init__(self, period, operation="mean", *, running=False, skip_missing=True):
        self.period, self.operation = period, operation
        self.running, self.skip_missing = running, skip_missing
        self.values = deque() if running else deque(maxlen=period)
        self.total = Decimal(0)

    @property
    def full(self):
        return len(self.values) == self.period

    def push(self, value):
        self.values.append(value)
        if self.running:
            # Addition before eviction is part of the original numerical contract.
            self.total += value
            if len(self.values) > self.period:
                self.total -= self.values.popleft()

    def current(self):
        if not self.full:
            return None
        if self.skip_missing and any(value is None for value in self.values):
            return None
        if self.operation == "max":
            return max(self.values)
        if self.operation == "min":
            return min(self.values)
        if self.operation == "wma":
            return sum_products(range(1, len(self.values) + 1), self.values) / (
                self.period * (self.period + 1) // 2
            )
        total = self.total if self.running else sum(self.values)
        return total if self.operation == "sum" else total / self.period

    def update(self, value, *, include_current=True):
        if include_current:
            self.push(value)
            return self.current()
        result = self.current()
        self.push(value)
        return result


class SmoothingKernel:
    def __init__(self, window, exponential=False, *, first_close=False):
        self.window, self.exponential = window, exponential
        self.first_close = first_close
        # First-close EMA rounds alpha at construction; seeded EMA computes it
        # at each update. Keep both policies in one recurrence.
        self.alpha = Decimal(2) / (window + 1) if first_close else None
        self.accumulator = RollingWindow(window, running=True, skip_missing=False)
        self.value = None

    @property
    def history(self):
        return self.accumulator.values

    @property
    def total(self):
        return self.accumulator.total

    def update(self, value):
        if self.first_close and value is None:
            return None
        if self.exponential and self.value is not None:
            alpha = self.alpha if self.first_close else Decimal(2) / (self.window + 1)
            self.value = alpha * value + (1 - alpha) * self.value
        elif self.first_close:
            self.value = value
        else:
            self.accumulator.push(value)
            if self.accumulator.full:
                self.value = self.accumulator.current()
        return self.value


class EMADifference:
    """Two exponential averages, sharing the same seed policy and input clock."""

    def __init__(self, fast, slow, *, first_close=False):
        self.first_close = first_close
        self.fast, self.slow = (
            SmoothingKernel(period, True, first_close=first_close) for period in (fast, slow)
        )

    def update(self, value):
        fast, slow = self.fast.update(value), self.slow.update(value)
        if not self.first_close and slow is None:
            return None
        return fast - slow


class MACDKernel(EMADifference):
    def __init__(self, fast=12, slow=26, signal=9, *, first_close=False):
        super().__init__(fast, slow, first_close=first_close)
        self.signal = SmoothingKernel(signal, True, first_close=first_close)

    def update_pair(self, close):
        macd = super().update(close)
        if macd is None:
            return None, None
        return macd, self.signal.update(macd)

    def update(self, close):
        return self.update_pair(close)

    def update_values(self, close):
        macd, signal = self.update_pair(close)
        return dict(macd=macd, signal=signal, histogram=None if signal is None else macd - signal)


class PriceChannel:
    def __init__(self, period, *, include_current=True):
        self.include_current = include_current
        self.high = RollingWindow(period, "max", skip_missing=include_current)
        self.low = RollingWindow(period, "min", skip_missing=include_current)

    def update(self, candle):
        if self.include_current:
            return {"upper": self.high.update(candle.high), "lower": self.low.update(candle.low)}
        # Evaluate both previous windows before advancing either one, preserving
        # recovery behavior when an invalid input causes a reduction error.
        result = {"lower": self.low.current(), "upper": self.high.current()}
        self.low.push(candle.low)
        self.high.push(candle.high)
        return result


class WilderKernel:
    """One Wilder recurrence, retaining running or contiguous-window seeding."""

    def __init__(self, period, *, reset_missing=False):
        self.period, self.reset_missing = period, reset_missing
        self.count, self.total, self.value = 0, Decimal(0), None
        self.seed = deque(maxlen=period) if reset_missing else None

    def update(self, value):
        if self.reset_missing:
            if value is None:
                self.value = None
                self.seed.clear()
                return None
        else:
            # Count advances even when an invalid input subsequently raises.
            self.count += 1
        if self.value is None:
            if self.reset_missing:
                self.seed.append(value)
                if len(self.seed) == self.period:
                    self.value = sum(self.seed) / self.period
            else:
                self.total += value
                if self.count == self.period:
                    self.value = self.total / self.period
        else:
            self.value = wilder_average(self.value, value, self.period)
        return self.value


def population_deviation(values, mean, period):
    """Population deviation with the original centered, two-pass Decimal formula."""
    return (sum_squares((value - mean for value in values), power=True) / period).sqrt()


def true_range(high, low, previous_close):
    """Range against a previous close; adapters retain their first-bar policy."""
    return max(high - low, abs(high - previous_close), abs(low - previous_close))


def wilder_average(previous, value, period):
    """Wilder recurrence with the historical multiplication/addition order."""
    return (previous * (period - 1) + value) / period


class RSIKernel:
    """Shared price changes and RSI, with explicit historical seed policies."""

    def __init__(self, period, *, contiguous=False):
        self.period, self.contiguous = period, contiguous
        self.previous, self.count = None, 0
        self.gain, self.loss = (
            (WilderKernel(period, reset_missing=True), WilderKernel(period, reset_missing=True))
            if contiguous
            else (Decimal(0), Decimal(0))
        )

    def update(self, current):
        if self.contiguous:
            # SeriesRSI historically coerces its scalar input before advancing.
            current = Decimal(current)
        elif self.previous is None:
            self.previous = current
            return None
        delta = current - self.previous if self.previous is not None else None
        self.previous = current
        if not self.contiguous:
            self.count += 1
        gain, loss = (
            (max(delta, Decimal(0)), max(-delta, Decimal(0))) if delta is not None else (None, None)
        )
        if self.contiguous:
            gain, loss = self.gain.update(gain), self.loss.update(loss)
            if gain is None or loss is None:
                return None
        else:
            # Keep both accumulations before either division, including the
            # original state changes when an invalid value raises.
            if self.count <= self.period:
                self.gain += gain
                self.loss += loss
                if self.count < self.period:
                    return None
                self.gain /= self.period
                self.loss /= self.period
            else:
                self.gain = wilder_average(self.gain, gain, self.period)
                self.loss = wilder_average(self.loss, loss, self.period)
            gain, loss = self.gain, self.loss
        return Decimal(50) if gain + loss == 0 else 100 * gain / (gain + loss)


class RateOfChange:
    """One ROC formula, preserving advancement before or after evaluation."""

    def __init__(self, period, *, append_before=True):
        self.append_before = append_before
        self.rows = deque(maxlen=period + int(append_before))

    def update(self, current):
        if self.append_before:
            self.rows.append(current)
        result = None
        if len(self.rows) == self.rows.maxlen:
            result = percentage_change(current, self.rows[0], factor_first=self.append_before)
        if not self.append_before:
            self.rows.append(current)
        return result


def linear_moments(values, period, coordinates):
    """Centered mean/cross-product, retaining caller-owned coordinate rounding."""
    mean = sum(values) / period
    centered = center_values(values, mean)
    numerator = sum_products(coordinates, centered)
    return mean, centered, numerator


def linear_projection(mean, slope, coordinate):
    return mean + slope * coordinate


def directional_movements(candle, previous, *, clamp_zero=False):
    """Preserve both historical zero exponents and first-candle conventions."""
    if previous is None:
        return Decimal(0), Decimal(0)
    up, down = candle.high - previous.high, previous.low - candle.low
    if clamp_zero:
        return (
            max(up, Decimal(0)) if up > down else Decimal(0),
            max(down, Decimal(0)) if down > up else Decimal(0),
        )
    return (
        up if up > 0 and up > down else Decimal(0),
        down if down > 0 and down > up else Decimal(0),
    )


def directional_index(plus, minus, *, zero=None, require_ready=False):
    if require_ready and plus is None:
        return None
    return 100 * abs(plus - minus) / (plus + minus) if plus + minus else zero


def center_values(values, mean):
    return [value - mean for value in values]


def sum_squares(values, *, power=False):
    # Decimal power and multiplication are kept explicit for existing consumers.
    return sum(value**2 for value in values) if power else sum(value * value for value in values)


def sum_products(left, right):
    return sum(a * b for a, b in zip(left, right))


def correlation_denominator(variance_a, variance_b):
    return (variance_a * variance_b).sqrt()


def bounded_correlation(covariance, denominator, *, scale=None, limit=1, outer_min=False):
    value = covariance / denominator if scale is None else scale * covariance / denominator
    lower, upper = Decimal(-limit), Decimal(limit)
    return min(upper, max(lower, value)) if outer_min else max(lower, min(upper, value))


def percentage_change(current, base, *, factor_first=False):
    change = current / base - 1
    return 100 * change if factor_first else change * 100


def stochastic_percentage(current, low, span):
    return 100 * (current - low) / span


def candle_source(candle, source):
    if source == "close":
        return candle.close
    if source == "hl2":
        return (candle.high + candle.low) / 2
    if source == "hlc3":
        return (candle.high + candle.low + candle.close) / 3
    if source == "ohlc4":
        return (candle.open + candle.high + candle.low + candle.close) / 4
    raise ValueError(f"Unknown candle source: {source}")
