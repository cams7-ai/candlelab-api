"""Registration and presentation of trend references and UTC-session components."""

from candlelab.domain.strategy_types import Parameters
from .factories import decimal_factory
from .trend_components import (
    BBTrendParameters,
    WoodiesParameters,
    ChandelierParameters,
    KrollParameters,
    VolatilityStopParameters,
    PMOParameters,
    SpecialKParameters,
    AlligatorParameters,
    DaysParameters,
    BBTrend,
    WoodiesCCI,
    Chandelier,
    ChandeKroll,
    PMO,
    SpecialK,
    Alligator,
    VolatilityStop,
)
from .session_components import (
    DailyADR,
    DevelopingPivot,
)


def register_trends(registry, spec):
    entries = {
        "BBTREND@1": (
            "BBTrend — bandas 20/50",
            BBTrendParameters,
            BBTrend,
            ("value",),
            "close",
            "FULL_POPULATION_BANDS_SHORT_LONG_DISTANCE_OVER_SHORT_MEAN",
        ),
        "WOODIES_CCI@1": (
            "CCI Woodies — componentes 14/6",
            WoodiesParameters,
            WoodiesCCI,
            ("main", "turbo"),
            "hlc",
            "TWO_FULL_TYPICAL_PRICE_CCIS_NO_WOODIES_PATTERNS",
        ),
        "CHANDE_KROLL@1": (
            "Chande Kroll — referências de stop",
            KrollParameters,
            ChandeKroll,
            ("long_stop", "short_stop"),
            "ohlc",
            "CURRENT_EXTREMES_FIRST_TR_WILDER_SECOND_WINDOW_MAX_MIN",
        ),
        "CHANDELIER_EXIT@1": (
            "Chandelier Exit — referências brutas",
            ChandelierParameters,
            Chandelier,
            ("long_stop", "short_stop"),
            "ohlc",
            "CURRENT_EXTREMES_PLUS_MINUS_WILDER_ATR_NO_POSITION_STATE",
        ),
        "PMO@1": (
            "Price Momentum Oscillator",
            PMOParameters,
            PMO,
            ("value", "signal"),
            "close",
            "FIRST_ROC_NULL_ALPHA_2_OVER_PERIOD_FACTOR_10_SIGNAL_STANDARD_EMA",
        ),
        "SPECIAL_K@1": (
            "Pring Special K — 12 componentes",
            SpecialKParameters,
            SpecialK,
            ("value", "signal"),
            "close",
            "FIXED_12_ROCS_SMA_WEIGHTS_1234_DOUBLE_SMA_SIGNAL_NO_PARTIAL_SUM",
        ),
        "WILLIAMS_ALLIGATOR@1": (
            "Williams Alligator — HL2 e deslocamentos causais",
            AlligatorParameters,
            Alligator,
            ("jaw", "teeth", "lips"),
            "high_low",
            "WILDER_HL2_SMA_SEEDS_POSITIVE_BAR_DELAYS_NO_BACKFILL",
        ),
        "VOLATILITY_STOP@1": (
            "Volatility Stop — referência causal de fechamento",
            VolatilityStopParameters,
            VolatilityStop,
            ("value",),
            "ohlc",
            "FIRST_TR_WILDER_INITIAL_BULL_CLOSE_EXTREMES_STATE_RESET_ON_REVERSAL",
        ),
        "DAILY_ADR@1": (
            "Amplitude média de dias UTC anteriores completos",
            DaysParameters,
            lambda p: DailyADR(p.days),
            ("value",),
            "high_low_time",
            "PRIOR_COMPLETE_UTC_DAYS_ONLY_EXCLUDE_PARTIAL_FIRST_DAY",
        ),
        "DEVELOPING_PIVOT@1": (
            "Pivô diário em formação — projeção observada",
            Parameters,
            lambda p: DevelopingPivot(),
            ("value",),
            "hlc_time",
            "CURRENT_UTC_DAY_OBSERVED_HIGH_LOW_AND_CURRENT_CLOSE",
        ),
    }
    registry.update(
        {
            key: spec(name, params, decimal_factory(factory), outputs, source, initialization)
            for key, (name, params, factory, outputs, source, initialization) in entries.items()
        }
    )


def trend_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    kind = indicator_id.split("@")[0]
    names = {
        "BBTREND": "BBTrend",
        "WOODIES_CCI": "Woodies CCI",
        "CHANDE_KROLL": "Kroll",
        "CHANDELIER_EXIT": "Chandelier",
        "PMO": "PMO",
        "SPECIAL_K": "Special K",
        "WILLIAMS_ALLIGATOR": "Alligator",
        "VOLATILITY_STOP": "Vol. Stop",
        "ANCHORED_VWAP": "VWAP inicial",
        "VWAP_PERIODIC": "VWAP periódico",
        "DAILY_ADR": "ADR diário",
        "PIVOTS_STANDARD": "Pivô diário",
        "DAILY_TWAP": "TWAP diário",
        "DEVELOPING_PIVOT": "Pivô em formação",
    }
    if kind not in names:
        return None
    oscillator = kind in {"BBTREND", "WOODIES_CCI", "PMO", "SPECIAL_K"}
    pane = key if oscillator or kind == "DAILY_ADR" else "price"
    unit = "index" if oscillator else "price"
    labels = {
        "value": names[kind],
        "signal": "Sinal",
        "main": "CCI principal",
        "turbo": "CCI turbo",
        "long_stop": names[kind] + " comprado",
        "short_stop": names[kind] + " vendido",
        "jaw": "Mandíbula",
        "teeth": "Dentes",
        "lips": "Lábios",
        "pivot": "P diário",
        "r1": "R1 diário",
        "s1": "S1 diário",
    }
    return SeriesDescriptor(
        label=f"{key} · {labels.get(output, output)}",
        unit=unit,
        pane=pane,
        style="histogram" if kind == "BBTREND" else "line",
    ).model_dump(mode="json")
