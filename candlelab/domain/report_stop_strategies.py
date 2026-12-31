"""Report stop strategies. Signals arm one-bar orders; fills alone change position state."""

from dataclasses import dataclass
from decimal import Decimal as D, localcontext

from pydantic import Field, model_validator

from candlelab.domain.indicators.extended import PositiveDecimal, PivotParameters
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.numbers import INDICATOR_CONTEXT, wire
from candlelab.domain.report_strategies import TradingParameters, one, over, under
from candlelab.domain.stop_orders import StopOrderIntent
from candlelab.domain.strategy_rules import feature_values
from candlelab.domain.strategy_types import (
    Window,
    Evaluation,
    StrategySpec,
    OrderContext,
)


class OffsetParameters(TradingParameters):
    tick: PositiveDecimal = "0.01"

    @model_validator(mode="after")
    def valid_tick(self):
        if not 0 <= D(self.tick) <= 1000000:
            raise ValueError("Exija 0 <= tick <= 1000000.")
        self.tick = wire(D(self.tick))
        return self


class ChannelParameters(OffsetParameters):
    lookback: Window = 5


class PriceChannelParameters(ChannelParameters):
    lookback: Window = 20
    tick: PositiveDecimal = "0"


class BandParameters(TradingParameters):
    period: Window = 20
    deviations: PositiveDecimal = "2"

    @model_validator(mode="after")
    def valid_width(self):
        if not D("0.1") <= D(self.deviations) <= 10:
            raise ValueError("Exija 0.1 <= deviations <= 10.")
        # Keep ordinary decimals when the parameters are validated again by the graph.
        self.deviations = wire(D(self.deviations))
        return self


class DirectedBandParameters(BandParameters):
    direction: int = Field(default=1, ge=1, le=1, strict=True, title="Direção comprada (Spot)")


class MomentumParameters(OffsetParameters):
    period: Window = 12


class PivotStopParameters(PivotParameters, OffsetParameters):
    pass


class ExpansionParameters(TradingParameters):
    period: Window = 5
    multiplier: PositiveDecimal = "0.75"

    @model_validator(mode="after")
    def valid_multiplier(self):
        if not 0 < D(self.multiplier) <= 100:
            raise ValueError("Exija 0 < multiplier <= 100.")
        self.multiplier = wire(D(self.multiplier))
        return self


@dataclass(frozen=True)
class StopPlan:
    buy: D | None = None
    sell: D | None = None
    buy_token: int | None = None
    sell_token: int | None = None


def channel_plan(strategy, c, values, previous):
    return StopPlan(
        values["channel_upper"] + D(strategy.p.tick),
        values["channel_lower"] - D(strategy.p.tick),
    )


def band_plan(strategy, c, v, old):
    pc = strategy.previous_candle.close if strategy.previous_candle else None
    buy = over(c.close, v["bollinger_lower"], pc, old.get("bollinger_lower"))
    sell = under(c.close, v["bollinger_upper"], pc, old.get("bollinger_upper"))
    return StopPlan(v["bollinger_lower"] if buy else None, v["bollinger_upper"] if sell else None)


def momentum_plan(strategy, c, v, old):
    buy = v["momentum"] > 0 and v["acceleration"] > 0
    sell = v["momentum"] < 0 and v["acceleration"] < 0
    return StopPlan(
        c.high + D(strategy.p.tick) if buy else None,
        c.low - D(strategy.p.tick) if sell else None,
    )


def pivot_plan(strategy, c, v, old):
    if v["pivot_high"] is not None:
        strategy.buy_level = v["pivot_high"] + D(strategy.p.tick)
        strategy.buy_token = strategy.count
    if v["pivot_low"] is not None:
        strategy.sell_level = v["pivot_low"] - D(strategy.p.tick)
        strategy.sell_token = strategy.count
    v.update(pivot_buy_stop=strategy.buy_level, pivot_sell_stop=strategy.sell_level)
    return StopPlan(
        strategy.buy_level, strategy.sell_level, strategy.buy_token, strategy.sell_token
    )


def expansion_plan(strategy, c, v, old):
    width = v["true_range_mean"] * D(strategy.p.multiplier)
    v.update(expansion_upper=c.close + width, expansion_lower=c.close - width)
    return StopPlan(v["expansion_upper"], v["expansion_lower"])


@dataclass(frozen=True)
class StopSpec:
    number: int
    name: str
    parameters: type
    features: object
    plan: object
    outputs: tuple[str, ...]
    ready_fields: tuple[str, ...]
    rules: str


def bands(p):
    return one(
        "BOLLINGER@1",
        {"period": p.period, "deviations": p.deviations},
        {"sma": "mean", "bollinger_lower": "lower", "bollinger_upper": "upper"},
    )


def channel(p):
    return one(
        "DONCHIAN@3",
        {"period": p.lookback, "window": "including_current"},
        {"channel_upper": "upper", "channel_lower": "lower"},
    )


BAND_OUTPUTS = ("sma", "bollinger_lower", "bollinger_upper")
CHANNEL_OUTPUTS = ("channel_upper", "channel_lower")
SPECS = {
    "TV_BOLLINGER_STOP@1": StopSpec(
        2,
        "Bollinger Bands — ordens stop",
        BandParameters,
        bands,
        band_plan,
        BAND_OUTPUTS,
        BAND_OUTPUTS,
        "Cruzamento acima da banda inferior arma compra stop na banda; cruzamento abaixo da superior arma saída stop. Não sai na média e não acrescenta ADX/stop percentual.",
    ),
    "TV_CHANNEL_BREAKOUT@1": StopSpec(
        4,
        "Channel breakout — ordens stop",
        ChannelParameters,
        channel,
        channel_plan,
        CHANNEL_OUTPUTS,
        CHANNEL_OUTPUTS,
        "Arma compra na máxima da janela + tick e saída na mínima − tick. Padrões: janela 5, tick 0,01; sem filtro ATR implícito.",
    ),
    "TV_MOMENTUM_STOP@1": StopSpec(
        10,
        "Momentum — ordens stop",
        MomentumParameters,
        lambda p: one(
            "MOMENTUM@1",
            {"period": p.period},
            {"momentum": "value", "acceleration": "acceleration"},
        ),
        momentum_plan,
        ("momentum", "acceleration"),
        ("momentum", "acceleration"),
        "Momentum absoluto e aceleração positivos armam compra em H+tick; negativos armam saída em L−tick. Reavalia e cancela no próximo fechamento.",
    ),
    "TV_PIVOT_REVERSAL@1": StopSpec(
        15,
        "Pivot reversal — ordens stop",
        PivotStopParameters,
        lambda p: one(
            "PIVOTS@1",
            {"left": p.left, "right": p.right},
            {"pivot_high": "high", "pivot_low": "low"},
        ),
        pivot_plan,
        ("pivot_high", "pivot_low", "pivot_buy_stop", "pivot_sell_stop"),
        (),
        "Topo confirmado arma compra +tick; fundo confirmado arma saída −tick. Níveis persistem, renovados por barra; uma ativação por pivô/lado, sem retroagir sinais.",
    ),
    "TV_VOLATILITY_EXPANSION@1": StopSpec(
        23,
        "Volatility expansion-close — ordens stop",
        ExpansionParameters,
        lambda p: one("TRUE_RANGE_MEAN@1", {"period": p.period}, {"true_range_mean": "value"}),
        expansion_plan,
        ("true_range_mean", "expansion_upper", "expansion_lower"),
        ("true_range_mean",),
        "Arma compra/saída em fechamento ± multiplicador × SMA(True Range); padrões 0,75 e 5 barras. Não exige rompimento pelo fechamento.",
    ),
}


class ReportStopStrategy:
    def __init__(self, p, spec):
        self.p, self.spec = p, spec
        self.indicator_graph, self.features = IndicatorGraph(), spec.features(p)
        self.count, self.in_position = 0, False
        self.previous_candle, self.previous_values = None, {}
        self.buy_level = self.sell_level = self.buy_token = self.sell_token = None
        self.used_buy_token = self.used_sell_token = self.pending_token = None
        self.active_sell = None
        self.primary_open_execution = False

    def configure_primary_execution(self):
        self.primary_open_execution = True

    def on_order_fill(self, side, price, context):
        self.in_position = side == "BUY"
        if context is not None and context.pivot_token is not None:
            if side == "BUY":
                self.used_buy_token = context.pivot_token
            else:
                self.used_sell_token = context.pivot_token

    def on_fill(self, side, price):
        self.in_position = side == "BUY"
        if side == "BUY":
            self.used_buy_token = self.pending_token
        else:
            self.used_sell_token = self.pending_token

    def on_close(self, c):
        with localcontext(INDICATOR_CONTEXT):
            self.count += 1
            # The report consumes a touched pivot sell level even while flat.
            # Observe that touch only now, after this bar's eligible orders were evaluated.
            if self.active_sell is not None and not (
                self.primary_open_execution and self.in_position
            ):
                level, token = self.active_sell
                if token is not None and c.low <= level:
                    self.used_sell_token = token
            values = feature_values(self.features, self.indicator_graph, c)
            calculations_ready = all(values[k] is not None for k in self.spec.ready_fields)
            ready = self.count >= max(1, self.p.warmup_bars) and calculations_ready
            plan = (
                self.spec.plan(self, c, values, self.previous_values)
                if calculations_ready
                else StopPlan()
            )
            # These keys must exist during warmup as well as after confirmation.
            values = {key: values.get(key) for key in self.spec.outputs}
            self.previous_candle, self.previous_values = c, dict(values)
            buy = (
                plan.buy
                if ready
                and plan.buy is not None
                and plan.buy > 0
                and (plan.buy_token is None or plan.buy_token != self.used_buy_token)
                else None
            )
            sell = (
                plan.sell
                if ready
                and plan.sell is not None
                and plan.sell > 0
                and (plan.sell_token is None or plan.sell_token != self.used_sell_token)
                else None
            )
            self.active_sell = (sell, plan.sell_token) if sell is not None else None
            side = (
                "SELL"
                if self.in_position and sell is not None
                else "BUY"
                if not self.in_position and buy is not None
                else None
            )
            order = None
            self.pending_token = None
            if side:
                self.pending_token = plan.sell_token if side == "SELL" else plan.buy_token
                order = StopOrderIntent(
                    trigger_price=sell if side == "SELL" else buy,
                    opposing_trigger_price=sell if side == "BUY" else None,
                    valid_open_time_ms=c.close_time_ms + 1,
                ).model_dump(mode="json")
            return Evaluation(
                values,
                ready,
                side,
                "WARMUP"
                if not ready
                else f"TV_{self.spec.number:02d}_STOP_{side}"
                if side
                else "NO_STOP_ORDER",
                order=order,
                order_context=OrderContext(self.pending_token) if order else None,
            )


def register_report_stop_strategies(registry):
    for key, spec in SPECS.items():
        registry[key] = StrategySpec(
            name=spec.name,
            parameters=spec.parameters,
            factory=lambda p, s=spec: ReportStopStrategy(p, s),
            category="individual",
            rules=spec.rules,
            limitations="Long-only, uma execução por barra, ordem válida somente na próxima abertura temporal prevista. Gap usa abertura; toque posterior usa gatilho, com horário intrabar desconhecido. Se ambos os gatilhos tocam, em caixa ignora a compra; comprado só vende. Mantém posição final, sem slippage ou sessões trimestrais. Não disponível em combinação livre, que ainda não suporta ordens stop.",
        )


def stop_series(strategy_id):
    from candlelab.domain.series import SeriesDescriptor

    result = {}
    for key in stop_spec(strategy_id).outputs:
        pane = (
            "momentum"
            if key in ("momentum", "acceleration")
            else "true_range"
            if key == "true_range_mean"
            else "price"
        )
        result[key] = SeriesDescriptor(label=key, unit="price", pane=pane).model_dump(mode="json")
    return result


def is_stop_strategy(identifier):
    from candlelab.domain.strategy_aliases import canonical_strategy_id

    return canonical_strategy_id(identifier) in SPECS


def stop_spec(identifier):
    if identifier in SPECS:
        return SPECS[identifier]
    from candlelab.domain.strategy_aliases import legacy_stop_spec

    return legacy_stop_spec(identifier)
