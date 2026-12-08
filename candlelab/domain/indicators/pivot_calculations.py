"""Pure pivot formulas shared by daily legacy and configurable calendar adapters."""

from decimal import Decimal as D


def traditional_pivots(high, low, close):
    pivot = (high + low + close) / 3
    return dict(pivot=pivot, r1=2 * pivot - low, s1=2 * pivot - high)


def calendar_pivot_levels(high, low, close, previous_open, current_open, method):
    spread = high - low
    base = traditional_pivots(high, low, close)
    pivot, r1, s1 = base["pivot"], base["r1"], base["s1"]
    r2 = pivot + spread
    s2 = pivot - spread
    r3 = high + 2 * (pivot - low)
    s3 = low - 2 * (high - pivot)
    r4 = r5 = s4 = s5 = None
    if method == "fibonacci":
        r1 = pivot + D(".382") * spread
        s1 = pivot - D(".382") * spread
        r2 = pivot + D(".618") * spread
        s2 = pivot - D(".618") * spread
        r3 = pivot + spread
        s3 = pivot - spread
    elif method == "woodie":
        pivot = (high + low + 2 * current_open) / 4
        r1 = 2 * pivot - low
        s1 = 2 * pivot - high
        r2 = pivot + spread
        s2 = pivot - spread
        r3 = high + 2 * (pivot - low)
        s3 = low - 2 * (high - pivot)
        r4 = r3 + spread
        s4 = s3 - spread
    elif method == "classic":
        r3 = pivot + 2 * spread
        s3 = pivot - 2 * spread
        r4 = pivot + 3 * spread
        s4 = pivot - 3 * spread
    elif method == "dm":
        x = (
            high + 2 * low + close
            if close < previous_open
            else 2 * high + low + close
            if close > previous_open
            else high + low + 2 * close
        )
        pivot = x / 4
        r1 = x / 2 - low
        s1 = x / 2 - high
        r2 = s2 = r3 = s3 = None
    elif method == "camarilla":
        r1 = close + spread * D("1.1") / 12
        s1 = close - spread * D("1.1") / 12
        r2 = close + spread * D("1.1") / 6
        s2 = close - spread * D("1.1") / 6
        r3 = close + spread * D("1.1") / 4
        s3 = close - spread * D("1.1") / 4
        r4 = close + spread * D("1.1") / 2
        s4 = close - spread * D("1.1") / 2
        r5 = high / low * close if low else None
        s5 = 2 * close - r5 if r5 is not None else None
    elif method == "traditional":
        r4 = r3 + (r2 - r1)
        s4 = s3 - (s1 - s2)
        r5 = r4 + (r2 - r1)
        s5 = s4 - (s1 - s2)
    return dict(
        pivot=pivot,
        r1=r1,
        r2=r2,
        r3=r3,
        r4=r4,
        r5=r5,
        s1=s1,
        s2=s2,
        s3=s3,
        s4=s4,
        s5=s5,
    )
