"""Registro de estratégias; indicadores incrementais sem acesso à carteira."""

from decimal import Decimal, localcontext
from typing import Protocol

from pydantic import Field, model_validator, field_validator

from candlelab.domain.components import allows_rsi
from candlelab.domain.errors import invalid
from candlelab.domain.indicators import MovingAverage as MovingAverage
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.strategy_types import Parameters, Window, Evaluation, StrategySpec
from candlelab.domain.numbers import INDICATOR_CONTEXT, decimal_input, wire
from candlelab.domain.strategy_rules import over, under, rsi_signals


class CrossParameters(Parameters):
    short_window: Window = 9
    long_window: Window = 21

    @model_validator(mode="after")
    def ordered(self):
        if self.short_window >= self.long_window:
            raise ValueError("Exija short_window < long_window.")
        return self


class RSIParameters(Parameters):
    period: Window = 14
    oversold: str = Field(
        default="30",
        pattern=r"^[0-9]+(?:\.[0-9]+)?$",
        max_length=40,
        description="Decimal: 0 < oversold < overbought < 100.",
        json_schema_extra={
            "x-decimal-exclusiveMinimum": "0",
            "x-decimal-exclusiveMaximum": "100",
        },
    )
    overbought: str = Field(
        default="70",
        pattern=r"^[0-9]+(?:\.[0-9]+)?$",
        max_length=40,
        description="Decimal: oversold < overbought < 100.",
        json_schema_extra={
            "x-decimal-exclusiveMinimum": "0",
            "x-decimal-exclusiveMaximum": "100",
        },
    )

    @field_validator("oversold", "overbought")
    @classmethod
    def normalized_threshold(cls, value, info):
        return wire(decimal_input(value, info.field_name))

    @model_validator(mode="after")
    def ordered(self):
        low, high = (
            decimal_input(self.oversold, "oversold"),
            decimal_input(self.overbought, "overbought"),
        )
        if not 0 < low < high < 100:
            raise ValueError("Exija 0 < oversold < overbought < 100.")
        return self


class FilterParameters(CrossParameters):
    rsi_period: Window = 14
    rsi_confirmation_min: str = Field(
        default="50",
        pattern=r"^[0-9]+(?:\.[0-9]+)?$",
        max_length=40,
        description="Decimal em [0,100].",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )

    @field_validator("rsi_confirmation_min")
    @classmethod
    def confirmation(cls, value):
        if not 0 <= decimal_input(value, "rsi_confirmation_min") <= 100:
            raise ValueError("Confirmação deve estar em [0,100].")
        return wire(decimal_input(value, "rsi_confirmation_min"))


class IncrementalStrategy(Protocol):
    def on_close(self, candle) -> Evaluation: ...


class CrossStrategy:
    def __init__(self, parameters, exponential=False, filtered=False):
        self.parameters = parameters
        self.indicator_graph = IndicatorGraph()
        self.filtered = filtered
        self.prefix = "ema" if exponential else "sma"
        self.previous = None

    def on_close(self, candle):
        with localcontext(INDICATOR_CONTEXT):
            indicator = self.prefix.upper() + "@1"
            short = self.indicator_graph.read(
                indicator, {"period": self.parameters.short_window}, candle
            )["value"]
            long = self.indicator_graph.read(
                indicator, {"period": self.parameters.long_window}, candle
            )["value"]
            rsi = (
                self.indicator_graph.read("RSI@1", {"period": self.parameters.rsi_period}, candle)[
                    "value"
                ]
                if self.filtered
                else None
            )
            values = {self.prefix + "_short": short, self.prefix + "_long": long}
            if self.filtered:
                values["rsi"] = rsi
            comparison = None if long is None else (short > long) - (short < long)
            previous, self.previous = self.previous, comparison
            side, reason = None, "NO_CROSS"
            ready = comparison is not None and previous is not None
            if not ready:
                reason = "WARMUP"
            elif over(comparison, 0, previous, 0):
                side, reason = "BUY", "CROSS_UP"
                if self.filtered and not allows_rsi(rsi, self.parameters.rsi_confirmation_min):
                    side, reason = None, "RSI_FILTER_BLOCKED"
            elif under(comparison, 0, previous, 0):
                side, reason = "SELL", "CROSS_DOWN"
            return Evaluation(values, ready, side, reason)


class RSIStrategy:
    def __init__(self, parameters):
        self.parameters = parameters
        self.indicator_graph = IndicatorGraph()
        self.previous = None

    def on_close(self, candle):
        with localcontext(INDICATOR_CONTEXT):
            current = self.indicator_graph.read(
                "RSI@1", {"period": self.parameters.period}, candle
            )["value"]
            previous, self.previous = self.previous, current
            ready = previous is not None and current is not None
            side, reason = None, "NO_CROSS" if ready else "WARMUP"
            buy, sell = rsi_signals(
                current, previous, self.parameters.oversold, self.parameters.overbought
            )
            if buy:
                side, reason = "BUY", "EXIT_OVERSOLD"
            elif sell:
                side, reason = "SELL", "EXIT_OVERBOUGHT"
            return Evaluation({"rsi": current}, ready, side, reason)


REGISTRY = {
    "SMA_CROSS@1": StrategySpec("Cruzamento SMA", CrossParameters, CrossStrategy),
    "EMA_CROSS@1": StrategySpec(
        "Cruzamento EMA", CrossParameters, lambda p: CrossStrategy(p, exponential=True)
    ),
    "RSI_REVERSION@1": StrategySpec("Reversão RSI", RSIParameters, RSIStrategy),
    "SMA_RSI_FILTER@1": StrategySpec(
        "SMA com confirmação RSI",
        FilterParameters,
        lambda p: CrossStrategy(p, filtered=True),
        components=[
            {"strategy_id": "SMA_CROSS@1", "role": "signal"},
            {"strategy_id": "RSI_CONFIRMATION@1", "role": "filter"},
        ],
    ),
}


def resolve(strategy_id, parameters):
    spec = strategy_spec(strategy_id)
    if spec is None:
        raise invalid("strategy_id", "Estratégia/versão desconhecida.")
    from pydantic import ValidationError

    try:
        parsed = spec.parameters.model_validate(parameters)
        if spec.required_data:
            from candlelab.domain.tutorial_data import rows_from_json

            rows_from_json(parsed.auxiliary_json, strategy_id.split("@")[0])
        if strategy_id == "MACHINE_LEARNING@1" and Decimal(parsed.sell_probability) >= Decimal(
            parsed.buy_probability
        ):
            raise ValueError("Exija sell_probability < buy_probability.")
        if strategy_id == "PAIRS_TRADING@1" and Decimal(parsed.stop_z) <= Decimal(parsed.entry_z):
            raise ValueError("Exija entry_z < stop_z.")
        return spec, parsed
    except (ValidationError, ValueError) as exc:
        raise invalid("parameters", str(exc)) from None


def strategy_spec(identifier):
    spec = REGISTRY.get(identifier)
    if spec is not None:
        return spec
    from candlelab.domain.strategy_aliases import ALIASES, alias_spec

    return alias_spec(identifier, REGISTRY) if identifier in ALIASES else None


def strategy_definition(identifier):
    from candlelab.domain.combinations import CUSTOM_ID, combinable

    spec = strategy_spec(identifier)
    if spec is None or identifier == CUSTOM_ID:
        raise invalid("strategy_id", "Estratégia/versão desconhecida.")
    return {
        "id": identifier,
        "name": spec.name,
        "parameters_schema": spec.parameters.model_json_schema(),
        "defaults": spec.parameters().model_dump(),
        "category": spec.category,
        "rules": spec.rules,
        "limitations": spec.limitations,
        "required_data": spec.required_data,
        "combinable": combinable(identifier, spec),
        "composition_role": spec.composition_role,
        "components": spec.components,
    }


def catalog():
    from candlelab.domain.combinations import CUSTOM_ID

    return [strategy_definition(key) for key in REGISTRY if key != CUSTOM_ID]


from candlelab.domain.tutorial import register  # noqa: E402

register(REGISTRY)

from candlelab.domain.rule_updates import register_rule_updates  # noqa: E402

register_rule_updates(REGISTRY)

from candlelab.domain.combinations import CUSTOM_ID, CUSTOM_SPEC  # noqa: E402

REGISTRY[CUSTOM_ID] = CUSTOM_SPEC


from candlelab.domain.report_strategies import register_report_strategies  # noqa: E402

register_report_strategies(REGISTRY)


from candlelab.domain.report_stop_strategies import register_report_stop_strategies  # noqa: E402

register_report_stop_strategies(REGISTRY)


from candlelab.domain.report_final_strategies import register_final_strategies  # noqa: E402

register_final_strategies(REGISTRY)


from candlelab.domain.order_composition import register_order_composition  # noqa: E402

register_order_composition(REGISTRY)
