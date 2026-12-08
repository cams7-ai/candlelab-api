"""Market-order strategies from the local 23-strategy report.

Versioned separately from historical tutorial recipes. Their signals use causal
report calculations; the existing next-open engine keeps its financial policy.
"""

from dataclasses import dataclass
from decimal import Decimal as D, localcontext

from pydantic import Field, model_validator

from candlelab.domain.indicators.extended import (
    KeltnerParameters,
    MACDParameters,
    PivotParameters,
    SARParameters,
    StochasticParameters,
    SupertrendParameters,
    PositiveDecimal,
)
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.numbers import INDICATOR_CONTEXT
from candlelab.domain.strategy_types import Parameters, Window, Evaluation, StrategySpec


class TradingParameters(Parameters):
    warmup_bars: int = Field(
        default=240, ge=0, le=10000, strict=True, title="Aquecimento (candles)"
    )


class PatternParameters(TradingParameters):
    pass


class ConsecutiveParameters(TradingParameters):
    count: Window = 3


class MAConfirmationParameters(TradingParameters):
    period: Window = 9
    confirmations: Window = 3


class KeltnerTrading(KeltnerParameters, TradingParameters):
    pass


class MACDTrading(MACDParameters, TradingParameters):
    pass


class SARTrading(SARParameters, TradingParameters):
    pass


class PivotTrading(PivotParameters, TradingParameters):
    pass


class SupertrendTrading(SupertrendParameters, TradingParameters):
    pass


class StochasticTrading(StochasticParameters, TradingParameters):
    oversold: PositiveDecimal = "20"
    overbought: PositiveDecimal = "80"

    @model_validator(mode="after")
    def thresholds(self):
        if not 0 <= D(self.oversold) < D(self.overbought) <= 100:
            raise ValueError("Exija 0 <= oversold < overbought <= 100.")
        return self


class RSITrading(TradingParameters):
    period: Window = 14
    oversold: PositiveDecimal = "30"
    overbought: PositiveDecimal = "70"

    @model_validator(mode="after")
    def thresholds(self):
        if not 0 <= D(self.oversold) < D(self.overbought) <= 100:
            raise ValueError("Exija 0 <= oversold < overbought <= 100.")
        return self


class MATrading(TradingParameters):
    short_window: Window = 9
    long_window: Window = 18

    @model_validator(mode="after")
    def ordered(self):
        if self.short_window >= self.long_window:
            raise ValueError("Exija short_window < long_window.")
        return self


@dataclass(frozen=True)
class Feature:
    indicator: str
    parameters: dict
    fields: dict[str, str]


def over(a, b, old_a, old_b):
    return all(v is not None for v in (a, b, old_a, old_b)) and old_a <= old_b and a > b


def under(a, b, old_a, old_b):
    return all(v is not None for v in (a, b, old_a, old_b)) and old_a >= old_b and a < b


def cross_rule(a, b):
    def evaluate(s, c, values, previous):
        left = c.close if a == "close" else values[a]
        old_left = (
            s.previous_candle.close if a == "close" and s.previous_candle else previous.get(a)
        )
        return (
            over(left, values[b], old_left, previous.get(b)),
            under(left, values[b], old_left, previous.get(b)),
        )

    return evaluate


def keltner_rule(s, c, v, old):
    pc = s.previous_candle.close if s.previous_candle else None
    return over(c.close, v["keltner_upper"], pc, old.get("keltner_upper")), under(
        c.close, v["keltner_lower"], pc, old.get("keltner_lower")
    )


def zero_macd(s, c, v, old):
    return over(v["macd_histogram"], D(0), old.get("macd_histogram"), D(0)), under(
        v["macd_histogram"], D(0), old.get("macd_histogram"), D(0)
    )


def inside(s, c, v, old):
    p = s.previous_candle
    pattern = p is not None and c.high < p.high and c.low > p.low
    return pattern and c.close > c.open, pattern and c.close < c.open


def outside(s, c, v, old):
    p = s.previous_candle
    pattern = p is not None and c.high > p.high and c.low < p.low
    return pattern and c.close > c.open, pattern and c.close < c.open


def consecutive(s, c, v, old):
    p = s.previous_candle
    s.up_count = s.up_count + 1 if p and c.close > p.close else 0
    s.down_count = s.down_count + 1 if p and c.close < p.close else 0
    v.update(up_count=D(s.up_count), down_count=D(s.down_count))
    return s.up_count >= s.p.count, s.down_count >= s.p.count


def confirmed_ma(s, c, v, old):
    ma = v["sma"]
    s.up_count = s.up_count + 1 if ma is not None and c.close > ma else 0
    s.down_count = s.down_count + 1 if ma is not None and c.close < ma else 0
    v.update(above_count=D(s.up_count), below_count=D(s.down_count))
    return s.up_count >= s.p.confirmations, s.down_count >= s.p.confirmations


def pivots(s, c, v, old):
    buy, sell = v["pivot_low"] is not None, v["pivot_high"] is not None
    if buy and sell:
        return not s.in_position, s.in_position
    return buy, sell


def rsi(s, c, v, old):
    return over(v["rsi"], D(s.p.oversold), old.get("rsi"), D(s.p.oversold)), under(
        v["rsi"], D(s.p.overbought), old.get("rsi"), D(s.p.overbought)
    )


def stochastic(s, c, v, old):
    buy = over(v["stoch_k"], v["stoch_d"], old.get("stoch_k"), old.get("stoch_d"))
    sell = under(v["stoch_k"], v["stoch_d"], old.get("stoch_k"), old.get("stoch_d"))
    return buy and v["stoch_k"] < D(s.p.oversold), sell and v["stoch_k"] > D(s.p.overbought)


def supertrend(s, c, v, old):
    return v["supertrend_state"] == 1 and old.get("supertrend_state") == -1, v[
        "supertrend_state"
    ] == -1 and old.get("supertrend_state") == 1


@dataclass(frozen=True)
class ReportSpec:
    number: int
    name: str
    parameters: type[Parameters]
    features: object
    rule: object
    outputs: tuple[str, ...]
    ready_fields: tuple[str, ...]
    rules: str
    first_trade_bar_warmup: bool = False


def one(indicator, parameters, fields):
    return (Feature(indicator, parameters, fields),)


SPECS = {
    "TV_CONSECUTIVE_UP_DOWN@1": ReportSpec(
        5,
        "Consecutive up/down",
        ConsecutiveParameters,
        lambda p: (),
        consecutive,
        ("up_count", "down_count"),
        (),
        "Compra após count altas consecutivas dos fechamentos; vende após count baixas. Igualdade reinicia a contagem.",
    ),
    "TV_INSIDE_BAR@1": ReportSpec(
        7,
        "Inside bar",
        PatternParameters,
        lambda p: (),
        inside,
        (),
        (),
        "Inside estrito; candle verde compra, vermelho vende, doji não sinaliza. Mercado na próxima abertura.",
    ),
    "TV_OUTSIDE_BAR@1": ReportSpec(
        12,
        "Outside bar",
        PatternParameters,
        lambda p: (),
        outside,
        (),
        (),
        "Outside estrito; candle verde compra, vermelho vende, doji não sinaliza. Mercado na próxima abertura.",
    ),
    "TV_MA_CONFIRMATION@1": ReportSpec(
        11,
        "Moving average crossover — confirmação",
        MAConfirmationParameters,
        lambda p: one("SMA@1", {"period": p.period}, {"sma": "value"}),
        confirmed_ma,
        ("sma", "above_count", "below_count"),
        ("sma",),
        "Compra após confirmations fechamentos acima da SMA; vende após confirmations abaixo. Não é cruzamento entre duas médias.",
    ),
    "TV_KELTNER@1": ReportSpec(
        8,
        "Keltner channels",
        KeltnerTrading,
        lambda p: one(
            "KELTNER@1",
            {"period": p.period, "atr_period": p.atr_period, "multiplier": p.multiplier},
            {
                "keltner_mean": "mean",
                "keltner_upper": "upper",
                "keltner_lower": "lower",
                "atr": "atr",
            },
        ),
        keltner_rule,
        ("keltner_mean", "keltner_upper", "keltner_lower", "atr"),
        ("keltner_upper", "keltner_lower"),
        "Compra cruzando acima da banda superior; vende cruzando abaixo da inferior. EMA com semente no primeiro fechamento e ATR Wilder com primeiro TR.",
    ),
    "TV_MACD@1": ReportSpec(
        9,
        "MACD — histograma",
        MACDTrading,
        lambda p: one(
            "MACD@3",
            {"fast": p.fast, "slow": p.slow, "signal": p.signal, "initialization": "first_close"},
            {"macd": "macd", "macd_signal": "signal", "macd_histogram": "histogram"},
        ),
        zero_macd,
        ("macd", "macd_signal", "macd_histogram"),
        ("macd_histogram",),
        "Compra no cruzamento positivo do histograma; vende no negativo. Sem saída extra por desaceleração e sem stop percentual implícito.",
    ),
    "TV_PARABOLIC_SAR@1": ReportSpec(
        13,
        "Parabolic SAR — confirmação no fechamento",
        SARTrading,
        lambda p: one(
            "PARABOLIC_SAR@1",
            {"start": p.start, "increment": p.increment, "maximum": p.maximum},
            {"sar": "value"},
        ),
        cross_rule("close", "sar"),
        ("sar",),
        ("sar",),
        "Compra/venda por mudança de lado do fechamento contra SAR. Adaptação do relatório local; não arma stops intrabar.",
    ),
    "TV_PIVOT_EXTENSION@1": ReportSpec(
        14,
        "Pivot extension — confirmação causal",
        PivotTrading,
        lambda p: one(
            "PIVOTS@1",
            {"left": p.left, "right": p.right},
            {"pivot_high": "high", "pivot_low": "low"},
        ),
        pivots,
        ("pivot_high", "pivot_low"),
        (),
        "Fundo confirmado compra; topo confirmado vende. Sinal na barra de confirmação, nunca na barra passada do extremo. Se ambos confirmam, compra quando em caixa e vende quando comprado.",
    ),
    "TV_RSI@1": ReportSpec(
        18,
        "RSI — regras do relatório",
        RSITrading,
        lambda p: one("RSI@1", {"period": p.period}, {"rsi": "value"}),
        rsi,
        ("rsi",),
        ("rsi",),
        "RSI Wilder cruza acima de oversold para compra e abaixo de overbought para venda.",
    ),
    "TV_STOCHASTIC_SLOW@1": ReportSpec(
        19,
        "Stochastic slow",
        StochasticTrading,
        lambda p: one(
            "STOCHASTIC@1",
            {"period": p.period, "smooth_k": p.smooth_k, "smooth_d": p.smooth_d},
            {"stoch_k": "k", "stoch_d": "d"},
        ),
        stochastic,
        ("stoch_k", "stoch_d"),
        ("stoch_k", "stoch_d"),
        "Compra no cruzamento K acima de D com K < oversold; vende no cruzamento abaixo com K > overbought.",
    ),
    "TV_SUPERTREND@1": ReportSpec(
        20,
        "Supertrend — mudança de estado",
        SupertrendTrading,
        lambda p: one(
            "SUPERTREND@1",
            {"period": p.period, "multiplier": p.multiplier},
            {"supertrend": "value", "supertrend_state": "state", "atr": "atr"},
        ),
        supertrend,
        ("supertrend", "supertrend_state", "atr"),
        ("supertrend_state",),
        "Compra na mudança de estado -1 para +1; vende na mudança +1 para -1. ATR Wilder, primeiro estado baixista.",
    ),
    "TV_TWO_MA_CROSS@1": ReportSpec(
        22,
        "Two moving averages crossover",
        MATrading,
        lambda p: (
            Feature("SMA@1", {"period": p.short_window}, {"sma_short": "value"}),
            Feature("SMA@1", {"period": p.long_window}, {"sma_long": "value"}),
        ),
        cross_rule("sma_short", "sma_long"),
        ("sma_short", "sma_long"),
        ("sma_short", "sma_long"),
        "SMA curta cruza acima da longa para compra e abaixo para saída; padrões 9/18.",
    ),
}


class ReportStrategy:
    def __init__(self, p, spec):
        self.p, self.spec = p, spec
        self.indicator_graph = IndicatorGraph()
        self.features = spec.features(p)
        self.previous_candle, self.previous_values = None, {}
        self.up_count = self.down_count = self.count = 0
        self.in_position = False

    def on_fill(self, side, price):
        self.in_position = side == "BUY"

    def on_close(self, c):
        with localcontext(INDICATOR_CONTEXT):
            self.count += 1
            values = {}
            for feature in self.features:
                result = self.indicator_graph.read(feature.indicator, feature.parameters, c)
                values.update({key: result[source] for key, source in feature.fields.items()})
            buy, sell = self.spec.rule(self, c, values, self.previous_values)
            # Indicators and rule state are warmed from the very first candle.
            ready = (
                (
                    self.count >= max(1, self.p.warmup_bars)
                    if self.spec.first_trade_bar_warmup
                    else self.count > self.p.warmup_bars
                )
                and self.previous_candle is not None
                and all(values[k] is not None for k in self.spec.ready_fields)
            )
            self.previous_candle, self.previous_values = c, dict(values)
            side = ("SELL" if sell else "BUY" if buy else None) if ready else None
            return Evaluation(
                values,
                ready,
                side,
                "WARMUP"
                if not ready
                else f"TV_{self.spec.number:02d}_{side}"
                if side
                else "NO_SIGNAL",
            )


def register_report_strategies(registry):
    for key, spec in SPECS.items():
        registry[key] = StrategySpec(
            name=f"{spec.name} · relatório {spec.number:02d}",
            parameters=spec.parameters,
            factory=lambda p, s=spec: ReportStrategy(p, s),
            category="individual",
            rules=spec.rules,
            limitations="Implementação da edição local do relatório, não certificada pelo TradingView. Warmup padrão de 240 barras. Long-only; execução pelo motor NEXT_OPEN_ALL_IN_KEEP_OPEN@1, sem slippage, venda forçada final ou sessões trimestrais automáticas. Não implica igualdade financeira com o backtest documental.",
        )


def report_series(strategy_id):
    from candlelab.domain.series import SeriesDescriptor, descriptor

    spec = SPECS[strategy_id]
    result = {}
    for key in spec.outputs:
        if key in ("stoch_k", "stoch_d"):
            item = SeriesDescriptor(
                label=key,
                unit="index",
                pane="stochastic",
                bounds=(0, 100),
                threshold_parameters=("oversold", "overbought"),
            )
        elif key == "macd_histogram":
            item = SeriesDescriptor(label=key, unit="price", pane="macd", style="histogram")
        elif key in ("up_count", "down_count", "above_count", "below_count"):
            item = SeriesDescriptor(label=key, unit="count", pane="counts")
        elif key == "supertrend_state":
            item = SeriesDescriptor(
                label=key, unit="state", pane="supertrend_state", bounds=(-1, 1)
            )
        else:
            item = descriptor(key)
        result[key] = item.model_dump(mode="json")
    return result
