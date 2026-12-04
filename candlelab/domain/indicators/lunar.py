"""Geocentric ephemerides at actual UTC openings, same engine as report 063."""

from datetime import datetime, timezone
from decimal import Decimal as D
import astronomy
from candlelab.domain.strategy_types import Parameters
from candlelab.domain.errors import invalid


class MoonPhases:
    def __init__(self, p):
        self.next_quarter = None

    def update(self, c):
        try:
            date = datetime.fromtimestamp(c.open_time_ms / 1000, timezone.utc)
            if not 1700 <= date.year <= 2200:
                raise ValueError("Ephemeris validation range")
            time = astronomy.Time.Make(
                date.year,
                date.month,
                date.day,
                date.hour,
                date.minute,
                date.second + date.microsecond / 1e6,
            )
        except (ValueError, OverflowError, OSError):
            raise invalid(
                "open_time_ms", "Efemérides validadas para datas UTC de 1700 a 2200."
            ) from None
        angle = astronomy.MoonPhase(time)
        fraction = astronomy.Illumination(astronomy.Body.Moon, time).phase_fraction
        # Emit an event only when its actual astronomical instant is inside this
        # candle; the observation is published at close, matching annex 063.
        if self.next_quarter is None:
            self.next_quarter = astronomy.SearchMoonQuarter(time)
        quarter = None
        while self.next_quarter is not None:
            instant = int(
                datetime.fromisoformat(
                    str(self.next_quarter.time).replace("Z", "+00:00")
                ).timestamp()
                * 1000
            )
            if instant > c.close_time_ms:
                break
            if instant >= c.open_time_ms:
                quarter = D(self.next_quarter.quarter)
            self.next_quarter = astronomy.NextMoonQuarter(self.next_quarter)
        return dict(angle=D(str(angle)), illuminated_pct=D(str(fraction)) * 100, quarter=quarter)


def register_lunar(registry, spec):
    registry["MOON_PHASES@1"] = spec(
        "Fases da Lua — Astronomy Engine 2.1.19",
        Parameters,
        MoonPhases,
        ("angle", "illuminated_pct", "quarter"),
        "utc_candle_open_geocentric_ephemerides",
        "ASTRONOMY_ENGINE_2_1_19_NO_SYNTHETIC_CYCLE_OPEN_EPHEMERIDES_PHASE_EVENTS_INSIDE_CANDLE_AT_CLOSE",
    )


def lunar_presentation(indicator_id, output, key):
    if indicator_id != "MOON_PHASES@1":
        return None
    from candlelab.domain.series import SeriesDescriptor

    bounds = {"angle": (0, 360), "illuminated_pct": (0, 100), "quarter": (0, 3)}
    return SeriesDescriptor(
        label=f"{key} · {output}",
        unit="degrees"
        if output == "angle"
        else "percent"
        if output == "illuminated_pct"
        else "phase",
        pane=key + "_" + output,
        bounds=bounds[output],
    ).model_dump(mode="json")
