"""Daily profiles from immutable minute sources, aligned to the main UTC day."""

from decimal import Decimal, localcontext
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import INDICATOR_CONTEXT
from .profile_components import ProfileParameters, volume_profile
from .session_components import DAY_MS
from .intrabar_components import MINUTE_MS


def profile_source_levels(candles, parameters, heartbeat=None):
    """Only contiguous, complete UTC days publish levels for the following day."""
    p = ProfileParameters.model_validate(parameters)
    levels, rows = {}, []
    day = None
    last = None
    low = high = None
    complete = True

    def finish():
        if day is not None and complete and len(rows) == DAY_MS // MINUTE_MS:
            with localcontext(INDICATOR_CONTEXT):
                levels[day + DAY_MS] = dict(
                    **volume_profile(rows, low, high, p.bins, Decimal(p.value_area_fraction)),
                    previous_high=high,
                    previous_low=low,
                    profile_day_time_ms=Decimal(day),
                )

    for count, c in enumerate(candles, 1):
        if heartbeat and count % 100 == 0:
            heartbeat()
        if c.close_time_ms - c.open_time_ms + 1 != MINUTE_MS or c.open_time_ms % MINUTE_MS:
            raise invalid(
                "dataset_sources", "A fonte do perfil deve conter candles reais completos de 1m."
            )
        if last is not None and c.open_time_ms <= last:
            raise invalid(
                "dataset_sources", "A fonte de 1m deve estar em ordem, sem candles duplicados."
            )
        current = c.open_time_ms // DAY_MS * DAY_MS
        if current != day:
            finish()
            day, rows, low, high = current, [], c.low, c.high
            complete = c.open_time_ms == day
        elif c.open_time_ms != last + MINUTE_MS:
            complete = False
        with localcontext(INDICATOR_CONTEXT):
            rows.append((c.high + c.low + c.close, c.base_volume))
        low, high = min(low, c.low), max(high, c.high)
        last = c.open_time_ms
    finish()
    return levels


def profile_source_reader(candles, parameters, heartbeat=None):
    levels = profile_source_levels(candles, parameters, heartbeat)

    def read(c):
        day = c.open_time_ms // DAY_MS * DAY_MS
        if c.close_time_ms >= day + DAY_MS:
            raise invalid("interval", "O candle principal deve estar contido em um único dia UTC.")
        if day not in levels:
            raise invalid(
                "dataset_sources",
                "A fonte de 1m deve cobrir integralmente o dia UTC anterior a cada candle da sessão, sem lacunas.",
            )
        return levels[day]

    return read


def validate_profile_source(source, main, parameters):
    read = profile_source_reader(source, parameters)
    for c in main:
        read(c)
