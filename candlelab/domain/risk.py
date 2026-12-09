"""Pure risk calculations; callers retain signal/execution ordering."""

from decimal import Decimal
from fractions import Fraction


def percentage_stop(close, entry, stop_pct):
    return close <= percentage_stop_price(entry, stop_pct)


def trailing_atr(close, atr, multiple, previous):
    candidate = atr_stop_price(close, atr, multiple)
    return max(previous, candidate) if previous is not None else candidate


def percentage_stop_price(entry, percent):
    return entry * (1 - Decimal(percent) / 100)


def percentage_target_price(entry, percent):
    return entry * (1 + Decimal(percent) / 100)


def atr_stop_price(reference, atr, multiple):
    return reference - Decimal(multiple) * atr


def update_drawdown(peak, maximum, value):
    """Keep Decimal subtraction before exact Fraction division in the caller's context."""
    peak = max(peak, value)
    return peak, max(maximum, Fraction(peak - value) / Fraction(peak))


def drawdown_percent(maximum):
    return Decimal(maximum.numerator) / Decimal(maximum.denominator) * 100


def close_short_pnl(long_pnl, short_credit, gross, fee):
    # Preserve the grouped subtraction: reassociation can change Decimal rounding.
    return long_pnl + (short_credit - gross - fee)
