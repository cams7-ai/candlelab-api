"""Multiasset breadth, derivatives observations and published analyst consensus."""

from .external_snapshots import (
    BreadthParameters,
    OpenInterestParameters,
    TargetParameters,
    Breadth,
    OpenInterest,
    AnalystTargets,
)
from .factories import decimal_factory


def register_external(registry, spec):
    for suffix, name, kind in [
        ("LINE", "Linha A/D multiativos", "line"),
        ("RATIO", "Razão A/D multiativos", "ratio"),
        ("CVI", "CVI multiativos em USDT", "cvi"),
    ]:
        registry[f"BREADTH_{suffix}@1"] = spec(
            name,
            BreadthParameters,
            decimal_factory(lambda p, kind=kind: Breadth(p, kind)),
            ("value", "advances", "declines", "unchanged"),
            "explicit_synchronized_multiasset_close_quote_volume",
            "FIRST_ZERO_CUMULATIVE_CLOSE_VS_PREVIOUS_UNCHANGED_EXCLUDED_ZERO_DECLINES_NULL",
        )
    registry["OPEN_INTEREST@1"] = spec(
        "Open Interest — observações USD-M Futures",
        OpenInterestParameters,
        decimal_factory(OpenInterest),
        ("quantity", "value_usdt", "observed_at_ms"),
        "explicit_usdm_futures_observations",
        "LAST_OBSERVATION_INSIDE_CANDLE_NO_FILL_NO_SPOT_OI",
    )
    registry["ANALYST_PRICE_TARGET@1"] = spec(
        "Price Target — consenso publicado de analistas",
        TargetParameters,
        decimal_factory(AnalystTargets),
        ("low", "mean", "high", "analyst_count", "published_at_ms", "horizon_end_ms"),
        "explicit_sourced_analyst_consensus",
        "AS_OF_CLOSE_PUBLISHED_NOT_EXPIRED_EMPTY_UNAVAILABLE_NEVER_ESTIMATED_FROM_CANDLES",
    )


def external_presentation(indicator_id, output, key):
    if not (
        indicator_id.startswith("BREADTH_")
        or indicator_id in {"OPEN_INTEREST@1", "ANALYST_PRICE_TARGET@1"}
    ):
        return None
    from candlelab.domain.series import SeriesDescriptor

    unit = "count"
    pane = key
    if output.endswith("_ms"):
        unit = "timestamp_ms"
        pane = key + "_time"
    elif indicator_id == "ANALYST_PRICE_TARGET@1" and output in {"low", "mean", "high"}:
        unit = "price"
        pane = "price"
    elif output == "quantity":
        unit = "futures_open_interest"
    elif output == "value_usdt" or indicator_id == "BREADTH_CVI@1" and output == "value":
        unit = "USDT"
        pane = key + "_usdt"
    elif indicator_id == "BREADTH_RATIO@1" and output == "value":
        unit = "ratio"
        pane = key + "_ratio"
    return SeriesDescriptor(label=f"{key} · {output}", unit=unit, pane=pane).model_dump(mode="json")
