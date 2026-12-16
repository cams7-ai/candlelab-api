"""Causal synchronized quotes for atomic, prefunded two-market simulations."""

from candlelab.domain.numbers import wire
from candlelab.domain.spot_observations import MAX_QUOTE_AGE_MS

METHOD = "ARBITRAGE_TWO_BOOKS@1"
MAX_SKEW_MS = 1000


def observation(states, opening):
    quotes = []
    for state in states:
        quote = next((q for q in reversed(state.quotes) if q[0] <= opening), None)
        ticker = next((t for t in reversed(state.tickers) if t <= opening), None)
        if (
            quote is None
            or ticker is None
            or opening - quote[0] > MAX_QUOTE_AGE_MS
            or opening - ticker > MAX_QUOTE_AGE_MS
        ):
            return None
        quotes.append(quote)
    a, b = quotes
    if abs(a[0] - b[0]) > MAX_SKEW_MS:
        return None
    return {
        "row": {
            "open_time_ms": opening,
            "bid": wire(a[1]),
            "ask": wire(a[2]),
            "bid_b": wire(b[1]),
            "ask_b": wire(b[2]),
            "capacity_base": wire(min(a[3], b[3])),
        },
        "evidence": {
            "quote_times_ms": [a[0], b[0]],
            "update_ids": [a[4], b[4]],
            "max_quote_age_ms": MAX_QUOTE_AGE_MS,
            "max_skew_ms": MAX_SKEW_MS,
        },
    }
