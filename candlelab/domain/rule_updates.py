"""Corrected rules are explicit versions; historical @1 executions remain replayable."""

from dataclasses import replace

CORRECTED_RULES = {
    "BOLLINGER_RECOVERY": "Compra na recuperação da banda inferior somente com fechamento dentro das bandas; saída na média.",
    "MEAN_REVERSION": "Recuperação dentro das bandas com ADX baixo; saída na média.",
    "RSI_BOLLINGER": "RSI cruza recuperação e preço retorna ao interior das bandas no mesmo candle; saída na média.",
    "RANKING_CONFIRMATION": "Permite compras somente se BTC integrar o universo com liquidez mínima, estiver no top N e superar o ROC mínimo.",
    "MOMENTUM_RANKING": "Momentum confirmado e BTC presente no universo líquido, dentro do top N e acima do ROC mínimo; sai ao perder elegibilidade.",
}


def register_rule_updates(registry):
    from candlelab.domain.tutorial import TutorialStrategy

    for kind, rules in CORRECTED_RULES.items():
        original = registry.pop(kind + "@1")
        components = []
        for component in original.components:
            component = dict(component)
            child = component["strategy_id"].split("@")[0]
            if child in CORRECTED_RULES:
                component["strategy_id"] = child + "@2"
            components.append(component)
        registry[kind + "@2"] = replace(
            original,
            name=original.name + " — corrigida (v2)",
            factory=lambda p, k=kind: TutorialStrategy(p, k, rule_version=2),
            rules=rules,
            components=components,
        )


def historical_rule_spec(identifier, canonical):
    """Project the old descriptor and fix its rule policy without registering it."""
    from candlelab.domain.tutorial import TutorialStrategy
    from candlelab.domain.tutorial_catalog import DEFINITIONS, COMPONENT_RULES, recipe_components

    kind = identifier.split("@")[0]
    rules = next((row[3] for row in DEFINITIONS if row[0] == kind), COMPONENT_RULES.get(kind))
    return replace(
        canonical,
        name=canonical.name.removesuffix(" — corrigida (v2)"),
        rules=rules,
        limitations=canonical.limitations
        + f" Versão histórica @1; para novas análises use {kind}@2, que corrige a regra de entrada/seleção. Configurações antigas não são migradas automaticamente.",
        components=recipe_components(kind),
        factory=lambda p: TutorialStrategy(p, kind, rule_version=1),
    )
