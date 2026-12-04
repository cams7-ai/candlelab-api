"""Registration and presentation of causal context indicators."""

from .factories import decimal_factory
from .context_components import (
    CrossParameters,
    RibbonParameters,
    RegressionParameters,
    FractalParameters,
    RelativeTimeParameters,
    SessionParameters,
    AverageCross,
    AverageRibbon,
    RegressionChannel,
    WilliamsFractal,
    RelativeVolumeTime,
    UTCSessions,
)


def register_context(registry, spec):
    entries = {
        "MA_CROSS@1": (
            "Cruzamento de SMAs — referência causal",
            CrossParameters,
            AverageCross,
            ("fast", "slow", "crossing"),
            "close",
            "FULL_SMA_WINDOWS_CROSS_PREVIOUS_VALID_DIFFERENCE_INCLUDES_EQUALITY",
        ),
        "MA_RIBBON@1": (
            "Faixa de quatro SMAs",
            RibbonParameters,
            AverageRibbon,
            ("short", "medium", "long", "longest"),
            "close",
            "FOUR_INDEPENDENT_FULL_SMA_WINDOWS",
        ),
        "ROLLING_REGRESSION_CHANNEL@1": (
            "Canal OLS móvel — ponto final causal",
            RegressionParameters,
            RegressionChannel,
            ("mean", "upper", "lower"),
            "close",
            "FULL_WINDOW_OLS_ENDPOINT_POPULATION_RESIDUAL_DEVIATION_NO_BACKFILL",
        ),
        "WILLIAMS_FRACTAL@1": (
            "Fractais Williams — confirmação causal",
            FractalParameters,
            WilliamsFractal,
            ("high", "low", "pivot_time_ms"),
            "high_low",
            "SYMMETRIC_WINGS_TIES_ALLOWED_CONFIRMATION_TIME_NO_BACKFILL",
        ),
        "RELATIVE_VOLUME_TIME@1": (
            "Volume relativo por posição UTC",
            RelativeTimeParameters,
            RelativeVolumeTime,
            ("value",),
            "base_volume_time",
            "PRIOR_UTC_SLOTS_UP_TO_DAYS_REGULAR_OR_OBSERVED_CUMULATIVE_ZERO_MEAN_NULL",
        ),
        "UTC_SESSIONS@1": (
            "Recortes analíticos de sessões UTC",
            SessionParameters,
            UTCSessions,
            ("active_a", "active_b"),
            "open_time",
            "UTC_OPEN_START_INCLUSIVE_END_EXCLUSIVE_OVERNIGHT_ALLOWED_NOT_EXCHANGE_CALENDAR",
        ),
    }
    registry.update(
        {
            key: spec(name, params, decimal_factory(factory), outputs, source, init)
            for key, (name, params, factory, outputs, source, init) in entries.items()
        }
    )


def context_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    kind = indicator_id.split("@")[0]
    if kind not in {
        "MA_CROSS",
        "MA_RIBBON",
        "ROLLING_REGRESSION_CHANNEL",
        "WILLIAMS_FRACTAL",
        "RELATIVE_VOLUME_TIME",
        "UTC_SESSIONS",
    }:
        return None
    labels = dict(
        fast="SMA rápida",
        slow="SMA lenta",
        crossing="Cruzamento",
        short="SMA 1",
        medium="SMA 2",
        long="SMA 3",
        longest="SMA 4",
        mean="OLS final",
        upper="OLS superior",
        lower="OLS inferior",
        high="Fractal de topo confirmado",
        low="Fractal de fundo confirmado",
        pivot_time_ms="Origem do fractal",
        value="Volume relativo no horário",
        active_a="Recorte UTC A",
        active_b="Recorte UTC B",
    )
    unit, pane, bounds, style = "price", "price", None, "line"
    if output == "pivot_time_ms":
        unit, pane = "timestamp_ms", key + "_origin"
    elif output == "crossing":
        unit, pane, bounds, style = "state", key + "_cross", (-1, 1), "histogram"
    elif kind == "UTC_SESSIONS":
        unit, pane, bounds, style = "state", key, (0, 1), "histogram"
    elif kind == "RELATIVE_VOLUME_TIME":
        unit, pane = "ratio", key
    return SeriesDescriptor(
        label=f"{key} · {labels[output]}", unit=unit, pane=pane, bounds=bounds, style=style
    ).model_dump(mode="json")
