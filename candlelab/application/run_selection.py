"""Request selection and loaded execution sources, shared by single and quarterly jobs."""

import json
from dataclasses import dataclass
from typing import Any
from candlelab.domain.candles import Candle
from candlelab.domain.combinations import CombinationDefinition, CUSTOM_ID
from candlelab.domain.strategies import resolve
from candlelab.domain.strategy_types import Parameters, StrategySpec
from candlelab.domain.execution_profile import validate_intrabar
from candlelab.domain.errors import invalid


@dataclass(frozen=True)
class RunSelection:
    strategy_id: str
    spec: StrategySpec
    parameters: Parameters
    auxiliary_filename: str | None
    combination_snapshot: dict[str, Any] | None


def resolve_run_selection(store, request) -> RunSelection:
    snapshot = None
    filename = request.auxiliary_filename
    strategy_id, raw_parameters = request.strategy_id, request.parameters
    if request.combination_id:
        snapshot = store.combination(request.combination_id)
        definition = CombinationDefinition.model_validate(
            {k: v for k, v in snapshot.items() if k != "id"}
        )
        if definition.kind == "custom":
            strategy_id = CUSTOM_ID
            raw_parameters = {"definition_json": json.dumps(definition.model_dump())}
        else:
            strategy_id, raw_parameters = definition.strategy_id, definition.parameters
            filename = definition.auxiliary_filename
    spec, parameters = resolve(strategy_id, raw_parameters)
    return RunSelection(strategy_id, spec, parameters, filename, snapshot)


@dataclass(frozen=True)
class IntrabarSource:
    dataset: dict[str, Any]
    candles: list[Candle]


def load_intrabar_source(store, primary_dataset, source_id, *, message) -> IntrabarSource:
    dataset = store.dataset(source_id)
    if dataset["interval"] != "1m" or dataset["symbol"] != primary_dataset["symbol"]:
        raise invalid("intrabar_dataset_id", message)
    candles = list(store.candles(source_id))
    validate_intrabar(store.candles(primary_dataset["id"]), candles)
    return IntrabarSource(dataset, candles)


def prepare_secondary_source(store, dataset, config, spec, execution=None):
    if spec.required_data or spec.composition_role == "filter":
        raise invalid("secondary_signals", "Este modo exige estratégia OHLCV sem fontes externas.")
    if execution is not None and execution.intrabar_dataset_id:
        raise invalid(
            "secondary_signals",
            "Escolha o relógio secundário ou intrabarras de execução, exclusivamente.",
        )
    if not any(item["id"] == config.dataset_id for item in store.visual_sources(dataset["id"])):
        raise invalid(
            "secondary_signals", "Selecione uma fonte secundária vinculada a este principal."
        )
    source = store.validate_visual_source(dataset["id"], config.dataset_id)
    if source["interval"] != config.interval:
        raise invalid("secondary_signals", "O intervalo selecionado difere da fonte secundária.")
    from candlelab.domain.secondary_signals import validate_secondary_prices
    from candlelab.domain.candles import INTERVALS

    validate_secondary_prices(
        list(store.candles(dataset["id"])),
        list(store.candles(source["id"])),
        INTERVALS[dataset["interval"]],
        INTERVALS[source["interval"]],
        check_volume=True,
    )
    return source
