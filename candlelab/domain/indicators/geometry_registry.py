"""Versioned numerical geometry adaptations; no retrospective rewrites or drawings."""

from candlelab.domain.strategy_types import Parameters
from .factories import decimal_factory
from .zigzag_components import ZigzagParameters, ConfirmedZigzag, ZIGZAG_OUTPUTS
from .geometry_components import (
    AnchorParameters,
    TrendlineParameters,
    ChopZoneParameters,
    ChopZone,
    RangeGaps,
    PivotGeometry,
    GEOMETRY_OUTPUTS,
)


def register_geometry(registry, spec):
    registry["ZIGZAG_CONFIRMED@1"] = spec(
        "Zigzag — pivôs aceitos na confirmação",
        ZigzagParameters,
        decimal_factory(ConfirmedZigzag),
        ZIGZAG_OUTPUTS,
        "high_low",
        "CONFIRMED_PIVOTS_HIGH_THEN_LOW_STRICT_STRONGER_SAME_SIDE_ABSOLUTE_REVERSAL_INCLUSIVE_NO_BACKFILL",
    )
    registry["CHOP_ZONE@1"] = spec(
        "Chop Zone — inclinação normalizada do anexo",
        ChopZoneParameters,
        decimal_factory(ChopZone),
        ("value", "zone"),
        "close_ohlc",
        "FIRST_VALUE_EMA_DIFFERENCE_OVER_WILDER_ATR_STRICT_THRESHOLD_ZERO_ATR_NULL",
    )
    registry["RANGE_GAPS@1"] = spec(
        "Gaps de amplitude — detecção causal",
        Parameters,
        decimal_factory(lambda p: RangeGaps()),
        ("lower", "upper", "direction"),
        "high_low_time",
        "STRICT_NON_OVERLAP_CONSECUTIVE_CONTIGUOUS_RANGES_NO_FILL_TRACKING",
    )
    for key, name, kind, params in [
        (
            "PIVOT_FIB_EXTENSION@1",
            "Fibonacci — extensão por âncoras confirmadas",
            "extension",
            AnchorParameters,
        ),
        (
            "PIVOT_FIB_RETRACEMENT@1",
            "Fibonacci — retração por âncoras confirmadas",
            "retracement",
            AnchorParameters,
        ),
        (
            "PIVOT_PITCHFORK@1",
            "Pitchfork — projeções por âncoras confirmadas",
            "pitchfork",
            AnchorParameters,
        ),
        (
            "PIVOT_TRENDLINE@1",
            "Reta por dois extremos confirmados",
            "trendline",
            TrendlineParameters,
        ),
    ]:
        registry[key] = spec(
            name,
            params,
            decimal_factory(lambda p, kind=kind: PivotGeometry(p, kind)),
            GEOMETRY_OUTPUTS[kind],
            "high_low",
            "ONLINE_CONFIRMED_PIVOTS_TIES_ALLOWED_"
            + (
                "LAST_TWO_RAW_SAME_SIDE_EXTREMES"
                if kind == "trendline"
                else "THREE_ALTERNATING_REPLACE_STRONGER_SAME_SIDE"
            )
            + "_NO_BACKFILL",
        )


def geometry_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    kind = indicator_id.split("@")[0]
    if kind not in {
        "ZIGZAG_CONFIRMED",
        "CHOP_ZONE",
        "RANGE_GAPS",
        "PIVOT_FIB_EXTENSION",
        "PIVOT_FIB_RETRACEMENT",
        "PIVOT_PITCHFORK",
        "PIVOT_TRENDLINE",
    }:
        return None
    labels = dict(
        value="Inclinação/ATR" if kind == "CHOP_ZONE" else "Reta de pivôs",
        zone="Zona confirmada",
        lower="Gap inferior",
        upper="Gap superior",
        direction="Direção do gap",
        r_1000="Ext. 100%",
        r_1272="Ext. 127,2%",
        r_1618="Ext. 161,8%",
        r_0382="Retr. 38,2%",
        r_0500="Retr. 50%",
        r_0618="Retr. 61,8%",
        median="Mediana do garfo",
        parallel_b="Paralela B",
        parallel_c="Paralela C",
        a_time_ms="Origem A",
        b_time_ms="Origem B",
        c_time_ms="Origem C",
        first_time_ms="Primeira origem",
        second_time_ms="Segunda origem",
    )
    if kind == "ZIGZAG_CONFIRMED":
        labels.update(
            value="Extremo vigente",
            previous="Extremo anterior",
            high="Topo aceito na confirmação",
            low="Fundo aceito na confirmação",
            side="Lado do extremo vigente",
            pivot_time_ms="Origem do extremo vigente",
            previous_time_ms="Origem do extremo anterior",
        )
    unit, pane, bounds, style = "price", "price", None, "line"
    if output.endswith("_time_ms"):
        unit, pane = "timestamp_ms", key + "_origin"
    elif output in {"zone", "direction", "side"}:
        unit, pane, bounds, style = "state", key + "_state", (-1, 1), "histogram"
    elif kind == "CHOP_ZONE":
        unit, pane = "ratio", key
    return SeriesDescriptor(
        label=f"{key} · {labels[output]}", unit=unit, pane=pane, bounds=bounds, style=style
    ).model_dump(mode="json")
