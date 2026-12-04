"""Versioned profile approximation, with explicit minute source and presentation."""

from .factories import decimal_factory
from .profile_components import ProfileParameters, PriorDayVolumeProfile, PROFILE_OUTPUTS


def register_profiles(registry, spec):
    registry["PRIOR_DAY_VOLUME_PROFILE@1"] = spec(
        "Perfil do dia UTC anterior — aproximação HLC3/1m",
        ProfileParameters,
        decimal_factory(PriorDayVolumeProfile),
        PROFILE_OUTPUTS,
        "one_minute_ohlcv_base_volume",
        "PRIOR_COMPLETE_UTC_DAY_MINUTE_HLC3_BIN_ESTIMATE_LOWEST_POC_LEFT_TIES_ZERO_VOLUME_NULL_NO_BACKFILL",
        required_interval="1m",
    )


def profile_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    if indicator_id != "PRIOR_DAY_VOLUME_PROFILE@1":
        return None
    labels = dict(
        poc="POC aproximado",
        val="Área de valor inferior",
        vah="Área de valor superior",
        previous_high="Máxima do dia anterior",
        previous_low="Mínima do dia anterior",
        profile_day_time_ms="Origem do perfil diário (UTC ms)",
    )
    origin = output == "profile_day_time_ms"
    return SeriesDescriptor(
        label=f"{key} · {labels[output]}",
        unit="timestamp_ms" if origin else "price",
        pane=key + "_origin" if origin else "price",
        style="line",
    ).model_dump(mode="json")
