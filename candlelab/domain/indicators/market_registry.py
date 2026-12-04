"""Registration and presentation metadata for the market indicator expansion."""

from candlelab.domain.strategy_types import Parameters
from .extended import Period
from .factories import decimal_factory
from .market_components import (
    Accumulation,
    AdvanceDeclineBars,
    VolumeIndex,
    Chaikin,
    MoneyFlow,
    Volume,
    TakerVolume,
    Volume24H,
    Awesome,
    Balance,
    CMO,
    Williams,
    BollingerMetrics,
    AverageChain,
    Envelope,
    Force,
    PercentageOscillator,
    BullBear,
    Smoothed,
    Aroon,
    DPO,
    Trix,
    Alma,
    Period14,
    Period13,
    Period5,
    ChaikinPair,
    AwesomePair,
    OscillatorParameters,
    TrixParameters,
    EnvelopeParameters,
    BollingerParameters,
    AroonParameters,
    AlmaParameters,
)


def register_market_components(registry, spec):
    entries = {
        "ADVANCE_DECLINE_BARS@1": (
            "Advance-decline ratio — candles de alta/baixa",
            Period,
            AdvanceDeclineBars,
            ("value", "advances", "declines"),
            "open_close",
            "FULL_BAR_WINDOW_BODY_DIRECTION_DOJI_NO_VOTE_ZERO_DECLINES_NULL",
        ),
        "ADL@1": (
            "Acumulação/distribuição",
            Parameters,
            lambda p: Accumulation("ADL"),
            ("value",),
            "ohlcv",
            "FIRST_MFV_ZERO_RANGE_ZERO",
        ),
        "CMF@1": (
            "Chaikin Money Flow",
            Period,
            lambda p: MoneyFlow(p.period),
            ("value",),
            "ohlcv",
            "FULL_WINDOW_ZERO_VOLUME_NULL",
        ),
        "CHAIKIN_OSCILLATOR@1": (
            "Oscilador Chaikin",
            ChaikinPair,
            Chaikin,
            ("value",),
            "ohlcv",
            "FIRST_ADL_FIRST_VALUE_EMAS",
        ),
        "OBV@1": (
            "On-balance volume",
            Parameters,
            lambda p: Accumulation("OBV"),
            ("value",),
            "close_base_volume",
            "FIRST_ZERO_CLOSE_DIRECTION",
        ),
        "PVT@1": (
            "Price-volume trend",
            Parameters,
            lambda p: Accumulation("PVT"),
            ("value",),
            "close_base_volume",
            "FIRST_ZERO_FRACTIONAL_RETURN_VOLUME",
        ),
        "NET_VOLUME@1": (
            "Volume líquido por direção do fechamento",
            Parameters,
            lambda p: Accumulation("NET_VOLUME"),
            ("value",),
            "close_base_volume",
            "FIRST_ZERO_CLOSE_DIRECTION",
        ),
        "NVI@1": (
            "Índice de volume negativo",
            Parameters,
            lambda p: VolumeIndex(False),
            ("value",),
            "close_base_volume",
            "FIRST_1000_STRICT_VOLUME_DECREASE",
        ),
        "PVI@1": (
            "Índice de volume positivo",
            Parameters,
            lambda p: VolumeIndex(True),
            ("value",),
            "close_base_volume",
            "FIRST_1000_STRICT_VOLUME_INCREASE",
        ),
        "MFI@1": (
            "Money Flow Index",
            Period14,
            lambda p: MoneyFlow(p.period, True),
            ("value",),
            "hlc_base_volume",
            "FIRST_NEUTRAL_FLOW_ZERO_TOTAL_NULL",
        ),
        "VOLUME@1": (
            "Volume e média simples",
            Period,
            lambda p: Volume(p.period),
            ("value", "mean"),
            "base_volume",
            "CURRENT_VOLUME_FULL_SMA_WINDOW",
        ),
        "TAKER_VOLUME@1": (
            "Volume agressor comprador/vendedor e delta",
            Parameters,
            lambda p: TakerVolume(),
            ("buy", "sell", "delta"),
            "base_volume_taker_base_volume",
            "SELL_NEGATIVE_DELTA_BUY_MINUS_SELL",
        ),
        "CVD@1": (
            "Delta acumulado por agressor Binance",
            Parameters,
            lambda p: TakerVolume(True),
            ("value",),
            "base_volume_taker_base_volume",
            "SUM_FROM_FIRST_BAR",
        ),
        "VOLUME_24H@1": (
            "Volume financeiro em 24 horas",
            Parameters,
            lambda p: Volume24H(),
            ("value",),
            "quote_volume_time",
            "COMPLETE_24H_QUOTE_VOLUME_SUM",
        ),
        "AWESOME_OSCILLATOR@1": (
            "Awesome Oscillator",
            AwesomePair,
            Awesome,
            ("value",),
            "high_low",
            "FULL_SMA_WINDOWS_HL2",
        ),
        "BALANCE_OF_POWER@1": (
            "Balance of Power suavizado",
            Period5,
            lambda p: Balance(p.period),
            ("value",),
            "ohlc",
            "FULL_SMA_WINDOW_ZERO_RANGE_NULL",
        ),
        "CMO@1": (
            "Chande Momentum Oscillator",
            Period14,
            lambda p: CMO(p.period),
            ("value",),
            "close",
            "FIRST_ZERO_FULL_WINDOW_ZERO_TOTAL_NULL",
        ),
        "WILLIAMS_R@1": (
            "Williams %R",
            Period14,
            lambda p: Williams(p.period),
            ("value",),
            "hlc",
            "CURRENT_CHANNEL_ZERO_RANGE_NULL",
        ),
        "BOLLINGER_METRICS@1": (
            "Bollinger %B e largura percentual",
            BollingerParameters,
            BollingerMetrics,
            ("percent_b", "width_pct"),
            "close",
            "FULL_POPULATION_VARIANCE_ZERO_RANGE_NULL",
        ),
        "DEMA@1": (
            "Média exponencial dupla",
            Period,
            lambda p: AverageChain(p.period, "DEMA"),
            ("value",),
            "close",
            "FIRST_VALUE_EMA_CHAIN",
        ),
        "TEMA@1": (
            "Média exponencial tripla",
            Period,
            lambda p: AverageChain(p.period, "TEMA"),
            ("value",),
            "close",
            "FIRST_VALUE_EMA_CHAIN",
        ),
        "ENVELOPE@1": (
            "Envelope percentual da média simples",
            EnvelopeParameters,
            Envelope,
            ("mean", "upper", "lower"),
            "close",
            "FULL_SMA_WINDOW_PERCENT_BANDS",
        ),
        "ELDER_FORCE@1": (
            "Elder Force Index",
            Period13,
            lambda p: Force(p.period),
            ("value",),
            "close_base_volume",
            "FIRST_CHANGE_ZERO_FIRST_VALUE_EMA",
        ),
        "PPO@1": (
            "Oscilador percentual de preço",
            OscillatorParameters,
            lambda p: PercentageOscillator(p, False),
            ("value", "signal"),
            "close",
            "FIRST_VALUE_EMAS_ZERO_DENOMINATOR_NULL",
        ),
        "PVO@1": (
            "Oscilador percentual de volume",
            OscillatorParameters,
            lambda p: PercentageOscillator(p, True),
            ("value", "signal"),
            "base_volume",
            "FIRST_VALUE_EMAS_ZERO_DENOMINATOR_NULL",
        ),
        "PERFORMANCE@1": (
            "Retorno simples desde o primeiro fechamento",
            Parameters,
            lambda p: Accumulation("PERFORMANCE"),
            ("value",),
            "close",
            "FIRST_CLOSE_ANCHOR_NO_TRADING_COSTS",
        ),
        "BULL_BEAR_POWER@1": (
            "Bull/Bear Power",
            Period13,
            lambda p: BullBear(p.period),
            ("bull", "bear"),
            "ohlc",
            "FIRST_VALUE_EMA_CLOSE_REFERENCE",
        ),
        "SMMA@1": (
            "Média suavizada Wilder",
            Period,
            lambda p: Smoothed(p.period),
            ("value",),
            "close",
            "FULL_SMA_SEED_WILDER",
        ),
        "AROON@1": (
            "Aroon e oscilador",
            AroonParameters,
            lambda p: Aroon(p.period),
            ("up", "down", "oscillator"),
            "high_low",
            "PERIOD_PLUS_ONE_BARS_RECENT_TIE_WINS",
        ),
        "DPO@1": (
            "Detrended Price Oscillator causal",
            Period,
            lambda p: DPO(p.period),
            ("value",),
            "close",
            "PAST_CLOSE_MINUS_CURRENT_SMA_NO_BACKFILL",
        ),
        "TRIX@1": (
            "TRIX e sinal",
            TrixParameters,
            Trix,
            ("value", "signal"),
            "close",
            "FIRST_VALUE_TRIPLE_EMA_FIRST_ROC_NULL",
        ),
        "ALMA@1": (
            "Arnaud Legoux Moving Average",
            AlmaParameters,
            Alma,
            ("value",),
            "close",
            "FULL_GAUSSIAN_WEIGHTS_WINDOW",
        ),
    }

    registry.update(
        {
            key: spec(
                name, parameters, decimal_factory(constructor), outputs, source, initialization
            )
            for key, (
                name,
                parameters,
                constructor,
                outputs,
                source,
                initialization,
            ) in entries.items()
        }
    )


# Presentation belongs to the analysis snapshot; calculation factories stay pure.
PRESENTATIONS = {
    "ADL": ("volume", None),
    "CMF": ("ratio", (-1, 1)),
    "CHAIKIN_OSCILLATOR": ("volume", None),
    "OBV": ("volume", None),
    "PVT": ("volume", None),
    "NET_VOLUME": ("volume", None),
    "NVI": ("index", None),
    "PVI": ("index", None),
    "MFI": ("index", (0, 100)),
    "VOLUME": ("volume", None),
    "TAKER_VOLUME": ("volume", None),
    "CVD": ("volume", None),
    "VOLUME_24H": ("quote_currency", None),
    "AWESOME_OSCILLATOR": ("price", None),
    "BALANCE_OF_POWER": ("ratio", (-1, 1)),
    "CMO": ("index", (-100, 100)),
    "WILLIAMS_R": ("index", (-100, 0)),
    "BOLLINGER_METRICS": ("ratio", None),
    "DEMA": ("price", None),
    "TEMA": ("price", None),
    "ENVELOPE": ("price", None),
    "ELDER_FORCE": ("price_volume", None),
    "PPO": ("percent", None),
    "PVO": ("percent", None),
    "PERFORMANCE": ("percent", None),
    "BULL_BEAR_POWER": ("price", None),
    "SMMA": ("price", None),
    "AROON": ("index", (0, 100)),
    "DPO": ("price", None),
    "TRIX": ("percent", None),
    "ALMA": ("price", None),
}


def market_presentation(indicator_id, output, key):
    from candlelab.domain.series import SeriesDescriptor

    kind = indicator_id.split("@")[0]
    if kind == "ADVANCE_DECLINE_BARS":
        count = output != "value"
        labels = dict(
            value="Razão alta/baixa", advances="Candles de alta", declines="Candles de baixa"
        )
        return SeriesDescriptor(
            label=f"{key} · {labels[output]}",
            unit="count" if count else "ratio",
            pane=key + "_counts" if count else key,
            style="line",
        ).model_dump(mode="json")
    if kind not in PRESENTATIONS:
        return None
    unit, bounds = PRESENTATIONS[kind]
    pane = "price" if kind in {"DEMA", "TEMA", "ENVELOPE", "SMMA", "ALMA"} else key
    style = (
        "histogram"
        if kind in {"NET_VOLUME", "AWESOME_OSCILLATOR"}
        or (kind == "VOLUME" and output == "value")
        or (kind == "TAKER_VOLUME" and output in {"buy", "sell"})
        else "line"
    )
    if kind == "AROON" and output == "oscillator":
        bounds, pane = (-100, 100), key + "_oscillator"
    if kind == "BOLLINGER_METRICS" and output == "width_pct":
        unit, pane = "percent", key + "_width"
    labels = {
        "value": kind,
        "mean": "Média",
        "upper": "Superior",
        "lower": "Inferior",
        "buy": "Comprador",
        "sell": "Vendedor (negativo)",
        "delta": "Delta agressor",
        "signal": "Sinal",
        "percent_b": "%B",
        "width_pct": "Largura (%)",
        "bull": "Bull Power",
        "bear": "Bear Power",
        "up": "Aroon Up",
        "down": "Aroon Down",
        "oscillator": "Aroon Oscillator",
    }
    return SeriesDescriptor(
        label=f"{key} · {labels.get(output, output)}",
        unit=unit,
        pane=pane,
        style=style,
        bounds=bounds,
    ).model_dump(mode="json")
