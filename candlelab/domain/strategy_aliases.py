"""Historical contracts with fixed policies over shared strategy executors."""

from dataclasses import dataclass, replace
from candlelab.domain.rule_updates import CORRECTED_RULES

from candlelab.domain.report_stop_strategies import (
    DirectedBandParameters,
    PriceChannelParameters,
    ReportStopStrategy,
    SPECS,
)


@dataclass(frozen=True)
class StrategyAlias:
    target: str
    parameters: type | None = None
    number: int = 0
    name: str = ""
    rules: str = ""
    policy: str = "stop"


ALIASES = {
    "TV_BOLLINGER_DIRECTED_STOP@1": StrategyAlias(
        "TV_BOLLINGER_STOP@1",
        DirectedBandParameters,
        3,
        "Bollinger Bands Directed — Spot comprado",
        "Mesmo cálculo e ordens da Bollinger 02 com direction=1. Outras direções são rejeitadas; não se simula short em Spot.",
    ),
    "TV_PRICE_CHANNEL@1": StrategyAlias(
        "TV_CHANNEL_BREAKOUT@1",
        PriceChannelParameters,
        16,
        "Price channel — ordens stop",
        "Compra stop na máxima e saída stop na mínima da janela 20; tick adicional zero por padrão. Níveis calculados no fechamento anterior à execução.",
    ),
}


ALIASES.update(
    {kind + "@1": StrategyAlias(kind + "@2", policy="historical_rules") for kind in CORRECTED_RULES}
)
ALIASES["TV_TECHNICAL_RATINGS@1"] = StrategyAlias(
    "TV_TECHNICAL_RATINGS@2", policy="historical_ratings"
)


def canonical_strategy_id(identifier):
    alias = ALIASES.get(identifier)
    return alias.target if alias else identifier


def legacy_stop_spec(identifier):
    alias = ALIASES[identifier]
    # Report numbers remain part of historical event reasons, even though the
    # rule, feature calculator and order planner come from one canonical spec.
    return replace(
        SPECS[alias.target],
        parameters=alias.parameters,
        number=alias.number,
        name=alias.name,
        rules=alias.rules,
    )


def alias_spec(identifier, registry):
    alias = ALIASES[identifier]
    if alias.policy == "historical_rules":
        from candlelab.domain.rule_updates import historical_rule_spec

        return historical_rule_spec(identifier, registry[alias.target])
    if alias.policy == "historical_ratings":
        from candlelab.domain.report_final_strategies import final_spec
        from candlelab.domain.report_strategies import ReportStrategy

        historical = final_spec(identifier)
        return replace(
            registry[alias.target],
            parameters=historical.parameters,
            name=historical.name,
            rules=historical.rules,
            factory=lambda p: ReportStrategy(p, historical),
        )
    historical = legacy_stop_spec(identifier)
    return replace(
        registry[alias.target],
        parameters=alias.parameters,
        name=alias.name,
        rules=alias.rules,
        factory=lambda p: ReportStopStrategy(p, historical),
    )


def canonical_parameters(identifier, parameters):
    alias = ALIASES.get(identifier)
    if alias is None:
        return identifier, dict(parameters)
    if alias.policy != "stop":
        raise ValueError(
            "O contrato histórico fixa regras diferentes; preserve seu ID para reproduzir os resultados."
        )
    parsed = alias.parameters.model_validate(parameters).model_dump()
    parsed.pop("direction", None)
    return alias.target, parsed
