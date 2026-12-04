"""Versioned cross-series calculations with explicit comparison snapshots."""

from .comparison_components import CorrelationParameters, CorrelationVariants, ReturnCorrelation
from .factories import decimal_factory


def register_comparisons(registry, spec):
    registry["RETURN_CORRELATION@1"] = spec(
        "Correlação de retornos — Pearson entre ativos",
        CorrelationParameters,
        decimal_factory(ReturnCorrelation),
        ("value",),
        "close_synchronized_explicit_comparison_close",
        "PERCENT_RETURNS_LAG_FULL_PAIRED_WINDOW_CENTERED_PEARSON_ZERO_VARIANCE_NULL_NO_FILL",
    )

    registry["CORRELATION@2"] = spec(
        "Correlação de Pearson — preços ou retornos",
        CorrelationVariants,
        decimal_factory(ReturnCorrelation),
        ("value",),
        "close_synchronized_explicit_comparison_close",
        "MODE_PRICES_OR_LAGGED_PERCENT_RETURNS_FULL_PAIRED_WINDOW_ZERO_VARIANCE_NULL_NO_FILL",
    )


def comparison_presentation(indicator_id, output, key):
    if indicator_id not in {"RETURN_CORRELATION@1", "CORRELATION@2"}:
        return None
    from candlelab.domain.series import SeriesDescriptor

    return SeriesDescriptor(
        label=f"{key} · Pearson dos retornos"
        if indicator_id == "RETURN_CORRELATION@1"
        else f"{key} · Pearson — fonte selecionada",
        unit="correlation",
        pane=key,
        bounds=(-1, 1),
    ).model_dump(mode="json")
