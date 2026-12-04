"""Registration/presentation of independent close-confirmed report adaptations."""

from .factories import decimal_factory
from .confirmation_components import (
    RSIDivergenceParameters,
    KnoxvilleParameters,
    ReversalParameters,
    BlockParameters,
    MissedParameters,
    Divergence,
    Reversal,
    BlockPivot,
    MissedPivot,
)


def register_confirmations(registry, spec):
    entries = {
        "RSI_DIVERGENCE@1": (
            "Divergência RSI — adaptação confirmada",
            RSIDivergenceParameters,
            lambda p: Divergence(p),
            ("oscillator", "bullish", "bearish", "pivot_time_ms"),
            "high_low_close",
            "PRICE_PIVOTS_SAME_SIDE_DISTANCE_RSI_AT_CENTRAL_BARS_CONFIRM_RIGHT_NO_BACKFILL",
        ),
        "KNOXVILLE_DIVERGENCE@1": (
            "Knoxville — divergência independente confirmada",
            KnoxvilleParameters,
            lambda p: Divergence(p, True),
            ("oscillator", "filter_rsi", "bullish", "bearish", "pivot_time_ms"),
            "high_low_close",
            "MOMENTUM_PRICE_PIVOTS_RSI_EXTREME_BETWEEN_CENTRAL_PIVOTS_EXCLUDE_CONFIRMATION_BARS",
        ),
        "ROB_BOOKER_REVERSAL@1": (
            "Rob Booker Reversal — conjunção do anexo",
            ReversalParameters,
            Reversal,
            ("macd", "stoch_k", "condition"),
            "high_low_close",
            "FIRST_VALUE_MACD_ZERO_CROSS_AND_CURRENT_SMOOTH_K_STRICT_LEVELS_NO_ORDERS",
        ),
        "UTC_BLOCK_PIVOT@1": (
            "Pivô do bloco UTC anterior completo",
            BlockParameters,
            BlockPivot,
            ("value",),
            "ohlc_time",
            "PREVIOUS_FULL_UTC_BLOCK_HLC_PIVOT_AVAILABLE_NEXT_BLOCK_EXCLUDE_PARTIAL_FIRST",
        ),
        "MISSED_PIVOT@1": (
            "Pivô não tocado — confirmação no fechamento do bloco",
            MissedParameters,
            MissedPivot,
            ("pivot", "missed_pivot"),
            "ohlc_time",
            "PREVIOUS_COMPLETE_BLOCK_PIVOT_UNTOUCHED_INCLUSIVE_RANGE_CURRENT_FULL_BLOCK_CLOSE_ONLY",
        ),
    }
    registry.update(
        {
            key: spec(name, params, decimal_factory(factory), outputs, source, init)
            for key, (name, params, factory, outputs, source, init) in entries.items()
        }
    )


def confirmation_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    kind = indicator_id.split("@")[0]
    if kind not in {
        "RSI_DIVERGENCE",
        "KNOXVILLE_DIVERGENCE",
        "ROB_BOOKER_REVERSAL",
        "UTC_BLOCK_PIVOT",
        "MISSED_PIVOT",
    }:
        return None
    labels = dict(
        oscillator="RSI" if kind == "RSI_DIVERGENCE" else "Momentum absoluto",
        filter_rsi="RSI de filtro",
        bullish="Div. alta confirmada",
        bearish="Div. baixa confirmada",
        pivot_time_ms="Origem do pivô",
        macd="MACD",
        stoch_k="Estocástico K",
        condition="Condição de reversão",
        value="Pivô UTC anterior",
        pivot="Pivô UTC de referência",
        missed_pivot="Pivô não tocado confirmado",
    )
    unit, pane, bounds, style = "price", "price", None, "line"
    if output == "pivot_time_ms":
        unit, pane = "timestamp_ms", key + "_origin"
    elif output in {"bullish", "bearish", "condition"}:
        unit, pane, bounds, style = "state", key + "_conditions", (-1, 1), "histogram"
    elif output in {"filter_rsi", "stoch_k"} or (
        output == "oscillator" and kind == "RSI_DIVERGENCE"
    ):
        unit, pane, bounds = (
            "index",
            key + "_rsi" if output != "stoch_k" else key + "_stoch",
            (0, 100),
        )
    elif output in {"macd", "oscillator"}:
        pane = key + "_momentum"
    return SeriesDescriptor(
        label=f"{key} · {labels[output]}", unit=unit, pane=pane, bounds=bounds, style=style
    ).model_dump(mode="json")
