"""Requirements, registration and presentation for explicit minute input nodes."""

from .factories import decimal_factory
from .intrabar_components import IntrabarParameters, IntrabarVolume


def register_intrabar(registry, spec):
    entries = {
        "UP_DOWN_INTRABAR@1": (
            "Up/Down Volume — intrabarras de 1m",
            "up_down",
            ("up", "down", "bar_open_time_ms"),
            "DOJI_EQUAL_PREVIOUS_UP_INITIAL_UP",
        ),
        "VOLUME_DELTA_INTRABAR@1": (
            "Volume Delta OHLC — intrabarras de 1m",
            "delta",
            ("open", "high", "low", "close", "bar_open_time_ms"),
            "DOJI_COMPARE_PREVIOUS_CARRY_POLARITY_INITIAL_POSITIVE_ZERO_OPEN",
        ),
        "CVD_INTRABAR@1": (
            "CVD diário OHLC — intrabarras de 1m",
            "cvd",
            ("open", "high", "low", "close", "bar_open_time_ms"),
            "DELTA_POLARITY_CARRY_UTC_DAY_RESET_REQUIRE_OBSERVED_MIDNIGHT",
        ),
    }
    for key, (name, kind, outputs, initialization) in entries.items():
        registry[key] = spec(
            name,
            IntrabarParameters,
            decimal_factory(lambda p, kind=kind: IntrabarVolume(p, kind)),
            outputs,
            "one_minute_ohlcv_base_volume",
            "COMPLETE_UTC_5M_OR_60M_ONLY_DIRECTION_ESTIMATE_NOT_AGGRESSOR_" + initialization,
            required_interval="1m",
        )


def intrabar_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    kind = indicator_id.split("@")[0]
    if kind not in {"UP_DOWN_INTRABAR", "VOLUME_DELTA_INTRABAR", "CVD_INTRABAR"}:
        return None
    labels = dict(
        up="Volume alta 1m",
        down="Volume baixa 1m",
        open="Abertura",
        high="Máxima",
        low="Mínima",
        close="Fechamento",
        bar_open_time_ms="Origem da barra agregada",
    )
    timestamp = output == "bar_open_time_ms"
    return SeriesDescriptor(
        label=f"{key} · {labels[output]}",
        unit="timestamp_ms" if timestamp else "volume",
        pane=key + "_origin" if timestamp else key,
        style="histogram" if kind == "UP_DOWN_INTRABAR" else "line",
    ).model_dump(mode="json")
