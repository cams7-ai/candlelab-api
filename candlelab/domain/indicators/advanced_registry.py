"""Registration and presentation for additional momentum and adaptive components."""

from .factories import decimal_factory
from .market_components import Period14
from .advanced_components import (
    StochRSIParameters,
    RCIParameters,
    RibbonParameters,
    KlingerParameters,
    SMIParameters,
    ErgodicParameters,
    VigorParameters,
    RelativeVolatilityParameters,
    MedianParameters,
    StochRSI,
    McGinley,
    RCI,
    RCIRibbon,
    Klinger,
    StochasticMomentum,
    Ergodic,
    RelativeVigor,
    RelativeVolatility,
    MedianBands,
)


def register_advanced(registry, spec):
    entries = {
        "STOCH_RSI@1": (
            "Stochastic RSI",
            StochRSIParameters,
            StochRSI,
            ("k", "d"),
            "close",
            "WILDER_RSI_FLAT_50_FULL_STOCH_WINDOW_ZERO_RANGE_NULL",
        ),
        "MCGINLEY@1": (
            "McGinley Dynamic — sem fator k",
            Period14,
            lambda p: McGinley(p.period),
            ("value",),
            "close",
            "FIRST_CLOSE_SEED_QUARTIC_RATIO_NO_K_NONZERO_MAGNITUDE_LIMIT",
        ),
        "RCI@1": (
            "Rank Correlation Index",
            RCIParameters,
            lambda p: RCI(p.period),
            ("value",),
            "close",
            "FULL_WINDOW_SPEARMAN_AVERAGE_TIES_ZERO_VARIANCE_NULL",
        ),
        "RCI_RIBBON@1": (
            "RCI Ribbon",
            RibbonParameters,
            RCIRibbon,
            ("short", "medium", "long"),
            "close",
            "THREE_SPEARMAN_WINDOWS_9_26_52_AVERAGE_TIES",
        ),
        "KLINGER@1": (
            "Klinger Oscillator — Volume Force por OHLCV",
            KlingerParameters,
            Klinger,
            ("value", "signal"),
            "ohlcv",
            "FIRST_TREND_NEGATIVE_CM_RANGE_TIES_NEGATIVE_FIRST_VALUE_EMAS",
        ),
        "STOCHASTIC_MOMENTUM@1": (
            "Stochastic Momentum Index — amplitude",
            SMIParameters,
            StochasticMomentum,
            ("value", "signal"),
            "hlc",
            "CURRENT_CHANNEL_DOUBLE_EMA_DISTANCE_RANGE_RATIO_200",
        ),
        "SMI_ERGODIC@1": (
            "SMI Ergodic — razão e histograma",
            ErgodicParameters,
            Ergodic,
            ("value", "signal", "histogram"),
            "close",
            "FIRST_CHANGE_ZERO_DOUBLE_EMA_RATIO_SCALE_ONE_SIGNAL_EMA",
        ),
        "RELATIVE_VIGOR@1": (
            "Relative Vigor — corpo/amplitude",
            VigorParameters,
            lambda p: RelativeVigor(p.period),
            ("value", "signal"),
            "ohlc",
            "SYMMETRIC_1221_THEN_SMA_RATIO_SYMMETRIC_SIGNAL",
        ),
        "RELATIVE_VOLATILITY@1": (
            "Relative Volatility — desvio e direção",
            RelativeVolatilityParameters,
            RelativeVolatility,
            ("value",),
            "close",
            "POPULATION_STD_DIRECTION_MASKED_WILDER_ZERO_TOTAL_NULL",
        ),
        "MEDIAN_BANDS@1": (
            "Mediana HL2 com EMA e bandas ATR",
            MedianParameters,
            MedianBands,
            ("median", "ema", "upper", "lower"),
            "ohlc",
            "FULL_HL2_MEDIAN_FIRST_VALUE_EMA_FIRST_TR_WILDER",
        ),
    }
    registry.update(
        {
            key: spec(name, params, decimal_factory(factory), outputs, source, initialization)
            for key, (name, params, factory, outputs, source, initialization) in entries.items()
        }
    )


def advanced_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    kind = indicator_id.split("@")[0]
    names = {
        "STOCH_RSI": "StochRSI",
        "MCGINLEY": "McGinley",
        "RCI": "RCI",
        "RCI_RIBBON": "RCI",
        "KLINGER": "Klinger",
        "STOCHASTIC_MOMENTUM": "SMI amplitude",
        "SMI_ERGODIC": "SMI Ergodic",
        "RELATIVE_VIGOR": "Vigor",
        "RELATIVE_VOLATILITY": "Volatilidade relativa",
        "MEDIAN_BANDS": "Mediana",
    }
    if kind not in names:
        return None
    pane = "price" if kind in {"MCGINLEY", "MEDIAN_BANDS"} else key
    bounds = {
        "STOCH_RSI": (0, 100),
        "RCI": (-100, 100),
        "RCI_RIBBON": (-100, 100),
        "STOCHASTIC_MOMENTUM": (-100, 100),
        "SMI_ERGODIC": (-1, 1),
        "RELATIVE_VIGOR": (-1, 1),
        "RELATIVE_VOLATILITY": (0, 100),
    }.get(kind)
    unit = {
        "KLINGER": "volume_force",
        "MCGINLEY": "price",
        "MEDIAN_BANDS": "price",
        "SMI_ERGODIC": "ratio",
        "RELATIVE_VIGOR": "ratio",
    }.get(kind, "index")
    style = "line"
    if kind == "SMI_ERGODIC" and output == "histogram":
        pane, bounds, style = key + "_histogram", (-2, 2), "histogram"
    label = {
        "value": names[kind],
        "signal": "Sinal",
        "k": "K StochRSI",
        "d": "D StochRSI",
        "short": "RCI curto",
        "medium": "RCI médio",
        "long": "RCI longo",
        "histogram": "Ergodic − sinal",
        "median": "Mediana",
        "ema": "EMA da mediana",
        "upper": "Superior",
        "lower": "Inferior",
    }.get(output, output)
    return SeriesDescriptor(
        label=f"{key} · {label}", unit=unit, pane=pane, bounds=bounds, style=style
    ).model_dump(mode="json")
