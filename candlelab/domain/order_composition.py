"""Order-aware compositions for the explicit common execution contract only."""

import json
from typing import Literal
from pydantic import Field, field_validator
from candlelab.domain.strategy_rules import votes_match
from candlelab.domain.strategy_types import Parameters, Evaluation, StrategySpec


class OrderCompositionParameters(Parameters):
    members_json: str = Field(
        default='[{"strategy_id":"SMA_CROSS@1","parameters":{}},{"strategy_id":"RSI_REVERSION@1","parameters":{}}]',
        max_length=2000000,
        title="Componentes de sinais e ordens (JSON)",
        json_schema_extra={"contentMediaType": "application/json"},
    )
    buy_rule: Literal["all", "any"] = "all"
    sell_rule: Literal["all", "any"] = "any"

    @field_validator("members_json")
    @classmethod
    def members(cls, value):
        from candlelab.domain.strategies import resolve
        from candlelab.domain.execution_profile import validate_profile_strategy

        rows = json.loads(value)
        if not isinstance(rows, list) or not 2 <= len(rows) <= 8:
            raise ValueError("Use 2 a 8 componentes.")
        parsed = []
        for row in rows:
            if (
                not isinstance(row, dict)
                or set(row) != {"strategy_id", "parameters"}
                or row["strategy_id"] == "ORDER_COMBINATION@1"
            ):
                raise ValueError("Componente inválido ou recursivo.")
            spec, p = resolve(row["strategy_id"], row["parameters"])
            validate_profile_strategy(spec)
            parsed.append(dict(strategy_id=row["strategy_id"], parameters=p.model_dump()))
        encoded = [json.dumps(row, sort_keys=True) for row in parsed]
        if len(set(encoded)) != len(encoded):
            raise ValueError("Componentes idênticos repetidos.")
        return json.dumps(parsed, sort_keys=True, separators=(",", ":"))


class OrderComposition:
    def __init__(self, p):
        from candlelab.domain.strategies import resolve

        self.p = p
        self.strategies = []
        for row in json.loads(p.members_json):
            spec, parameters = resolve(row["strategy_id"], row["parameters"])
            self.strategies.append(spec.factory(parameters))

    def on_fill(self, side, price):
        for strategy in self.strategies:
            if hasattr(strategy, "on_fill"):
                strategy.on_fill(side, price)

    def on_close(self, c):
        evaluations = [s.on_close(c) for s in self.strategies]
        values = {
            f"member_{i + 1}__{key}": value
            for i, e in enumerate(evaluations)
            for key, value in e.values.items()
        }
        ready = all(e.ready for e in evaluations)
        if not ready:
            return Evaluation(values, False, None, "WARMUP")
        side = None
        for candidate, rule in [("SELL", self.p.sell_rule), ("BUY", self.p.buy_rule)]:
            votes = [e.side == candidate for e in evaluations]
            if votes_match(votes, rule):
                side = candidate
                break
        if side is None:
            return Evaluation(values, True, None, "NO_SIGNAL")
        orders = [e.order for e in evaluations if e.side == side and e.order]
        if len({json.dumps(order, sort_keys=True, default=str) for order in orders}) > 1:
            return Evaluation(values, True, None, "ORDER_CONFLICT")
        return Evaluation(
            values, True, side, "COMPOSED_" + side, order=orders[0] if orders else None
        )


def register_order_composition(registry):
    registry["ORDER_COMBINATION@1"] = StrategySpec(
        "Composição de sinais e ordens — execução comum",
        OrderCompositionParameters,
        OrderComposition,
        category="combination",
        rules="Votos all/any, saída prioritária; intenções incompatíveis geram ORDER_CONFLICT. Proteções definidas no perfil comum.",
        limitations="Exige UNIFORM_SPOT@1; não combina execução atômica multiativos nem confirmação maker externa.",
    )


def order_composition_series(parameters):
    from candlelab.domain.series import strategy_series

    p = OrderCompositionParameters.model_validate(parameters)
    return {
        f"member_{i + 1}__{key}": value
        for i, row in enumerate(json.loads(p.members_json))
        for key, value in strategy_series(row["strategy_id"], row["parameters"]).items()
    }
