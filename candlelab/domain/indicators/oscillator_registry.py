"""Versioned registration and analysis presentation for the oscillator expansion."""

from .factories import decimal_factory
from .market_components import Period14
from .oscillator_components import (
    KamaParameters,
    FisherParameters,
    ConnorsParameters,
    UltimateParameters,
    ChopParameters,
    CoppockParameters,
    EOMParameters,
    KSTParameters,
    RegressionParameters,
    TrendParameters,
    MassParameters,
    StrengthParameters,
    HVParameters,
    Kama,
    Fisher,
    Connors,
    Ulcer,
    Ultimate,
    Vortex,
    Choppiness,
    Coppock,
    Ease,
    KST,
    LinearWindow,
    Mass,
    TrueStrength,
    HistoricalVolatility,
)


def register_oscillators(registry, spec):
    entries = {
        "KAMA@1": (
            "Kaufman Adaptive Moving Average",
            KamaParameters,
            Kama,
            ("value",),
            "close",
            "CURRENT_CLOSE_SEED_AT_PERIOD_ZERO_NOISE_SLOW_RESPONSE",
        ),
        "FISHER@1": (
            "Fisher Transform e sinal anterior",
            FisherParameters,
            lambda p: Fisher(p.period),
            ("value", "signal"),
            "hl2",
            "FIRST_ZERO_PARTIAL_NORMALIZATION_ZERO_CLIP_0999",
        ),
        "CONNORS_RSI@1": (
            "Connors RSI",
            ConnorsParameters,
            Connors,
            ("value",),
            "close",
            "WILDER_PRICE_STREAK_RSI_STRICT_RANK_PRIOR_VALID_RETURNS",
        ),
        "ULCER_INDEX@1": (
            "Ulcer Index de preço",
            Period14,
            lambda p: Ulcer(p.period),
            ("value",),
            "close",
            "ROLLING_CLOSE_MAX_THEN_FULL_DRAWDOWN_SQUARE_WINDOW",
        ),
        "ULTIMATE_OSCILLATOR@1": (
            "Ultimate Oscillator",
            UltimateParameters,
            Ultimate,
            ("value",),
            "ohlc",
            "FIRST_PREVIOUS_CLOSE_CURRENT_FULL_WINDOWS_421",
        ),
        "VORTEX@1": (
            "Vortex Indicator",
            Period14,
            lambda p: Vortex(p.period),
            ("plus", "minus"),
            "high_low_close",
            "FIRST_MOVEMENT_NULL_FIRST_TR_HIGH_LOW",
        ),
        "CHOPPINESS@1": (
            "Choppiness Index",
            ChopParameters,
            lambda p: Choppiness(p.period),
            ("value",),
            "ohlc",
            "LOG_TR_PATH_OVER_CURRENT_RANGE_ZERO_RANGE_NULL",
        ),
        "COPPOCK@1": (
            "Coppock Curve",
            CoppockParameters,
            Coppock,
            ("value",),
            "close",
            "TWO_PRIOR_CLOSE_ROCS_FULL_WMA_WINDOW",
        ),
        "EASE_OF_MOVEMENT@1": (
            "Ease of Movement",
            EOMParameters,
            Ease,
            ("value",),
            "high_low_base_volume",
            "FIRST_MIDPOINT_CHANGE_NULL_ZERO_VOLUME_NULL_FULL_SMA",
        ),
        "KST@1": (
            "Know Sure Thing",
            KSTParameters,
            KST,
            ("value", "signal"),
            "close",
            "FOUR_ROCS_SMA_WEIGHTS_1234_FULL_SMA_SIGNAL",
        ),
        "LSMA@1": (
            "Least Squares Moving Average",
            RegressionParameters,
            lambda p: LinearWindow(p.period),
            ("value",),
            "close",
            "FULL_LINEAR_REGRESSION_CURRENT_ENDPOINT_NO_FORECAST",
        ),
        "MASS_INDEX@1": (
            "Mass Index",
            MassParameters,
            Mass,
            ("value",),
            "high_low",
            "FIRST_VALUE_EMA_RANGE_DOUBLE_EMA_FULL_RATIO_SUM",
        ),
        "TRUE_STRENGTH@1": (
            "True Strength Index — dupla suavização",
            StrengthParameters,
            TrueStrength,
            ("value", "signal"),
            "close",
            "FIRST_CHANGE_ZERO_DOUBLE_EMAS_ZERO_DENOMINATOR_NULL",
        ),
        "TREND_STRENGTH@1": (
            "Trend Strength Index — correlação com o tempo",
            TrendParameters,
            lambda p: LinearWindow(p.period, True),
            ("value",),
            "close",
            "FULL_PEARSON_CLOSE_BAR_INDEX_ZERO_VARIANCE_NULL",
        ),
        "HISTORICAL_VOLATILITY@1": (
            "Volatilidade histórica anualizada — cripto 365 dias",
            HVParameters,
            lambda p: HistoricalVolatility(p.period),
            ("value",),
            "close_time",
            "POPULATION_LOG_RETURNS_FULL_WINDOW_INTERVAL_ADAPTED_365_DAYS",
        ),
    }
    registry.update(
        {
            key: spec(name, params, decimal_factory(factory), outputs, source, initialization)
            for key, (name, params, factory, outputs, source, initialization) in entries.items()
        }
    )


def oscillator_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    kind = indicator_id.split("@")[0]
    if kind not in {
        "KAMA",
        "FISHER",
        "CONNORS_RSI",
        "ULCER_INDEX",
        "ULTIMATE_OSCILLATOR",
        "VORTEX",
        "CHOPPINESS",
        "COPPOCK",
        "EASE_OF_MOVEMENT",
        "KST",
        "LSMA",
        "MASS_INDEX",
        "TRUE_STRENGTH",
        "TREND_STRENGTH",
        "HISTORICAL_VOLATILITY",
    }:
        return None
    bounds = {
        "CONNORS_RSI": (0, 100),
        "ULTIMATE_OSCILLATOR": (0, 100),
        "TRUE_STRENGTH": (-100, 100),
        "TREND_STRENGTH": (-1, 1),
    }.get(kind)
    unit = {
        "KAMA": "price",
        "LSMA": "price",
        "COPPOCK": "percent",
        "ULCER_INDEX": "percent",
        "HISTORICAL_VOLATILITY": "annualized_percent",
        "VORTEX": "ratio",
        "TREND_STRENGTH": "correlation",
        "EASE_OF_MOVEMENT": "scaled_price_squared_per_volume",
    }.get(kind, "index")
    short_names = {
        "KAMA": "KAMA",
        "FISHER": "Fisher",
        "CONNORS_RSI": "Connors RSI",
        "ULCER_INDEX": "Ulcer",
        "ULTIMATE_OSCILLATOR": "Ultimate",
        "VORTEX": "Vortex",
        "CHOPPINESS": "CHOP",
        "COPPOCK": "Coppock",
        "EASE_OF_MOVEMENT": "EOM",
        "KST": "KST",
        "LSMA": "LSMA",
        "MASS_INDEX": "Mass",
        "TRUE_STRENGTH": "True Strength",
        "TREND_STRENGTH": "Trend corr.",
        "HISTORICAL_VOLATILITY": "Vol. anualizada",
    }
    label = {
        "value": short_names[kind],
        "signal": "Sinal",
        "plus": "Vortex +",
        "minus": "Vortex −",
    }.get(output, output)
    return SeriesDescriptor(
        label=f"{key} · {label}",
        unit=unit,
        pane="price" if kind in {"KAMA", "LSMA"} else key,
        bounds=bounds,
    ).model_dump(mode="json")
