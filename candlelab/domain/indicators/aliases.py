"""Legacy names are input adapters, never independent catalog registrations."""

from dataclasses import dataclass, field
from decimal import localcontext

from candlelab.domain.numbers import INDICATOR_CONTEXT
from candlelab.domain.strategy_types import Parameters
from .calendar_variants import AnchoredAverage, AnchoredAverageParameters, RibbonVariant
from .comparison_components import CorrelationParameters
from .configurable_variants import ConfigurableVWAP
from .context_components import RibbonParameters
from .extended import Period, MACDParameters
from .full_ratings import FullRatings, RatingsParameters, MA_VOTES
from .runtime import WindowParameters, VWAPParameters
from .trend_components import PeriodicVWAPParameters


@dataclass(frozen=True)
class IndicatorAlias:
    target: str
    parameters: type[Parameters]
    fixed: dict = field(default_factory=dict)
    outputs: tuple[str, ...] | None = None
    rename: dict = field(default_factory=dict)
    policy: str | None = None

    def rewrite(self, parameters):
        return dict(
            {self.rename.get(key, key): value for key, value in parameters.items()}, **self.fixed
        )


ALIASES = {
    "RETURN_CORRELATION@1": IndicatorAlias(
        "CORRELATION@2", CorrelationParameters, {"mode": "returns"}
    ),
    "MA_RIBBON@1": IndicatorAlias(
        "MA_RIBBON@2", RibbonParameters, {"average_type": "sma"}, policy="window_sum"
    ),
    "ANCHORED_VWAP@1": IndicatorAlias(
        "ANCHORED_VWAP@3",
        Parameters,
        {"anchor": "dataset", "source": "hlc3", "anchor_time_ms": 0, "period_days": 3},
        ("value",),
        policy="unchecked_clock",
    ),
    "ANCHORED_VWAP@2": IndicatorAlias("ANCHORED_VWAP@3", AnchoredAverageParameters),
    "VWAP@1": IndicatorAlias(
        "ANCHORED_VWAP@3",
        VWAPParameters,
        {"anchor": "day", "source": "hlc3", "anchor_time_ms": 0, "period_days": 3},
        ("value",),
        policy="unchecked_clock",
    ),
    "VWAP_PERIODIC@1": IndicatorAlias(
        "ANCHORED_VWAP@3",
        PeriodicVWAPParameters,
        {"anchor": "dataset_period", "source": "hlc3", "anchor_time_ms": 0},
        ("value",),
        rename={"days": "period_days"},
    ),
    "PIVOTS_STANDARD@1": IndicatorAlias(
        "PIVOTS_STANDARD@2",
        Parameters,
        {"method": "traditional", "period": "day"},
        ("pivot", "r1", "s1"),
    ),
    "DAILY_TWAP@1": IndicatorAlias(
        "TWAP@2",
        Parameters,
        {"anchor": "day", "source": "ohlc4", "anchor_time_ms": 0},
        ("value",),
        policy="unit_weights",
    ),
    "EMA@1": IndicatorAlias("EMA@3", WindowParameters, {"initialization": "sma_seed"}),
    "EMA@2": IndicatorAlias("EMA@3", Period, {"initialization": "first_close"}),
    "MACD@1": IndicatorAlias(
        "MACD@3",
        Parameters,
        {"initialization": "sma_seed", "fast": 12, "slow": 26, "signal": 9},
        ("macd", "signal"),
    ),
    "MACD@2": IndicatorAlias("MACD@3", MACDParameters, {"initialization": "first_close"}),
    "DONCHIAN@1": IndicatorAlias(
        "DONCHIAN@3", WindowParameters, {"window": "previous_candles"}, ("lower", "upper")
    ),
    "DONCHIAN@2": IndicatorAlias("DONCHIAN@3", Period, {"window": "including_current"}),
    "TECHNICAL_RATINGS_MA@1": IndicatorAlias(
        "TECHNICAL_RATINGS@3",
        Parameters,
        {"group": "mas", "ma_rules": "unshifted_cloud"},
        ("rating", *MA_VOTES),
        policy="ma_only",
    ),
    "TECHNICAL_RATINGS@2": IndicatorAlias(
        "TECHNICAL_RATINGS@3", RatingsParameters, {"ma_rules": "confirmed_cloud"}
    ),
}


def canonical_reference(identifier, parameters):
    alias = ALIASES.get(identifier)
    if alias is None:
        return identifier, dict(parameters)
    return alias.target, alias.rewrite(parameters)


class OutputProjection:
    def __init__(self, node, outputs):
        self.node, self.outputs = node, outputs

    def update(self, candle):
        values = self.node.update(candle)
        return {key: values[key] for key in self.outputs}


def alias_spec(alias, target, spec_type):
    outputs = alias.outputs if alias.outputs is not None else target.outputs

    def factory(parameters):
        parsed = target.parameters.model_validate(alias.rewrite(parameters.model_dump()))
        # Policy overrides preserve details absent from the public new schemas.
        if alias.policy == "ma_only":
            node = FullRatings(parsed, ma_only=True)
        elif alias.policy is not None:
            with localcontext(INDICATOR_CONTEXT):
                if alias.policy == "window_sum":
                    node = RibbonVariant(parsed, legacy_sma=True)
                elif alias.policy == "unchecked_clock":
                    node = ConfigurableVWAP(parsed, validate_clock=False)
                elif alias.policy == "unit_weights":
                    node = AnchoredAverage(parsed, weighted=False, unit_weights=True)
                else:
                    raise ValueError("Unknown indicator alias policy.")
        else:
            node = target.factory(parsed)
        return OutputProjection(node, outputs)

    return spec_type(
        target.name,
        alias.parameters,
        factory,
        outputs,
        target.source,
        target.initialization,
        target.required_interval,
    )
