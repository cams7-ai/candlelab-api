"""Pure risk calculations; callers retain signal/execution ordering."""

from decimal import Decimal


def percentage_stop(close, entry, stop_pct):
    return close <= entry * (1 - Decimal(stop_pct) / 100)


def trailing_atr(close, atr, multiple, previous):
    candidate = close - Decimal(multiple) * atr
    return max(previous, candidate) if previous is not None else candidate
