"""Prior complete UTC-day HLC3 volume profile estimate from actual minute candles."""

from decimal import Decimal as D
from typing import Annotated
from pydantic import Field, StrictInt
from candlelab.domain.errors import invalid
from candlelab.domain.strategy_types import Parameters
from .session_components import UTCSession, DAY_MS
from .intrabar_components import MINUTE_MS


class ProfileParameters(Parameters):
    bins: Annotated[StrictInt, Field(ge=2, le=200, title="Faixas de preço")] = 24
    value_area_fraction: str = Field(
        default="0.7", pattern=r"^\d+(?:\.\d+)?$", max_length=40, title="Fração da área de valor"
    )

    def model_post_init(self, context):
        value = D(self.value_area_fraction)
        if not D(0) < value <= 1:
            raise ValueError("Exija 0 < value_area_fraction <= 1.")
        text = format(value, "f")
        self.value_area_fraction = text.rstrip("0").rstrip(".") if "." in text else text


PROFILE_OUTPUTS = ("poc", "val", "vah", "previous_high", "previous_low", "profile_day_time_ms")


def volume_profile(rows, low, high, bins, fraction):
    """HLC sums and base volume; lowest POC bin and left-first expansion on ties."""
    hist = [D(0)] * bins
    total = sum((volume for _, volume in rows), D(0))
    if not total:
        return dict(poc=None, val=None, vah=None)
    if high == low:
        return dict(poc=low, val=low, vah=high)
    span = high - low
    for price_sum, volume in rows:
        index = min(bins - 1, int((price_sum - 3 * low) * bins / (3 * span)))
        hist[index] += volume
    peak = max(range(bins), key=hist.__getitem__)
    left = right = peak
    amount, target = hist[peak], fraction * total
    while amount < target and (left > 0 or right < bins - 1):
        lv = hist[left - 1] if left else D(-1)
        rv = hist[right + 1] if right < bins - 1 else D(-1)
        if rv > lv:
            right += 1
            amount += hist[right]
        else:
            left -= 1
            amount += hist[left]
    return dict(
        poc=low + span * (D(peak) + D("0.5")) / bins,
        val=low + span * left / bins,
        vah=low + span * (right + 1) / bins,
    )


class PriorDayVolumeProfile:
    def __init__(self, p):
        self.bins, self.fraction = p.bins, D(p.value_area_fraction)
        self.session, self.rows = UTCSession(), []
        self.values = dict.fromkeys(PROFILE_OUTPUTS)

    def update(self, c):
        if c.close_time_ms - c.open_time_ms + 1 != MINUTE_MS:
            raise invalid("interval", "Perfil do dia anterior exige candles reais completos de 1m.")
        changed, completed = self.session.update(c)
        if changed:
            self.values = dict.fromkeys(PROFILE_OUTPUTS)
            if completed is not None:
                self.values.update(
                    volume_profile(
                        self.rows, completed.low, completed.high, self.bins, self.fraction
                    ),
                    previous_high=completed.high,
                    previous_low=completed.low,
                    profile_day_time_ms=D(completed.day * DAY_MS),
                )
            self.rows = []
        self.rows.append((c.high + c.low + c.close, c.base_volume))
        return dict(self.values)
