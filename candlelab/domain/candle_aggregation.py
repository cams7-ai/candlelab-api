"""Shared OHLC reconstruction primitives; callers own coverage and error policies."""


def contiguous_bar(rows, start, duration_ms):
    return all(
        row.open_time_ms == start + index * duration_ms
        and row.close_time_ms == row.open_time_ms + duration_ms - 1
        for index, row in enumerate(rows)
    )


def aggregate_ohlc(rows):
    """Requires a nonempty, ordered group, checked by the caller."""
    return rows[0].open, max(row.high for row in rows), min(row.low for row in rows), rows[-1].close


def candle_ohlc(candle):
    return candle.open, candle.high, candle.low, candle.close
