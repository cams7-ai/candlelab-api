"""Resolve analysis source snapshots and validate coverage before queueing."""

import json
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import wire
from candlelab.domain.indicators.runtime import resolve_indicator


def prepare_analysis(store, dataset, request):
    source_snapshots = {}
    for selected in request.indicators:
        bindings = request.dataset_sources.get(selected.key)
        if bindings:
            loaded = {}
            for symbol, dataset_id in bindings.items():
                source = store.dataset(dataset_id)
                if source["symbol"] != symbol or source["interval"] != dataset["interval"]:
                    raise invalid(
                        "dataset_sources",
                        "Ativo/intervalo do vínculo não corresponde ao dataset escolhido.",
                    )
                loaded[symbol] = list(store.candles(dataset_id))
                source_snapshots.setdefault(selected.key, {})[symbol] = {
                    k: source[k] for k in ["id", "symbol", "interval", "content_hash"]
                }
            if selected.indicator_id in {"RETURN_CORRELATION@1", "CORRELATION@2"}:
                symbol = selected.parameters["comparison_symbol"]
                if set(bindings) != {symbol} or selected.parameters["comparison_json"] != "[]":
                    raise invalid(
                        "dataset_sources",
                        "Escolha um único dataset do ativo de comparação e remova o JSON manual.",
                    )
                selected.parameters["comparison_json"] = json.dumps(
                    [
                        dict(
                            open_time_ms=c.open_time_ms,
                            close_time_ms=c.close_time_ms,
                            close=wire(c.close),
                        )
                        for c in loaded[symbol]
                    ]
                )
            else:
                if (
                    set(bindings) != set(json.loads(selected.parameters["universe_json"]))
                    or selected.parameters["snapshot_json"] != "[]"
                ):
                    raise invalid(
                        "dataset_sources",
                        "Vincule exatamente o universo e remova o snapshot manual.",
                    )
                reference = next(iter(loaded.values()))
                for rows in loaded.values():
                    if [(c.open_time_ms, c.close_time_ms) for c in rows] != [
                        (c.open_time_ms, c.close_time_ms) for c in reference
                    ]:
                        raise invalid(
                            "dataset_sources",
                            "Os datasets do universo devem estar sincronizados.",
                        )
                selected.parameters["snapshot_json"] = json.dumps(
                    [
                        dict(
                            open_time_ms=c.open_time_ms,
                            close_time_ms=c.close_time_ms,
                            assets={
                                symbol: dict(
                                    close=wire(rows[i].close),
                                    quote_volume=wire(rows[i].quote_volume),
                                )
                                for symbol, rows in loaded.items()
                            },
                        )
                        for i, c in enumerate(reference)
                    ]
                )
    # Revalidate the resolved request, including its combined persistence-size budget.
    request = type(request).model_validate(request.model_dump())
    for selected in request.indicators:
        spec, resolved = resolve_indicator(selected.indicator_id, selected.parameters)
        if selected.indicator_id in {"RETURN_CORRELATION@1", "CORRELATION@2"}:
            from candlelab.domain.indicators.comparison_components import (
                validate_comparison_coverage,
            )

            validate_comparison_coverage(resolved, store.candles(dataset["id"]))
        if hasattr(resolved, "snapshot_json"):
            from candlelab.domain.indicators.external_snapshots import (
                validate_external_coverage,
            )

            validate_external_coverage(
                selected.indicator_id,
                resolved,
                store.candles(dataset["id"]),
                dataset["symbol"],
            )
        if selected.indicator_id == "TECHNICAL_RATINGS_MTF@1":
            from candlelab.domain.candles import INTERVALS
            from candlelab.domain.indicators.ratings_timeframes import TIMEFRAMES

            duration = INTERVALS[dataset["interval"]]
            if any(
                TIMEFRAMES[f] is not None and (TIMEFRAMES[f] < duration or TIMEFRAMES[f] % duration)
                for f in json.loads(resolved.timeframes_json)
            ):
                raise invalid(
                    "timeframes_json",
                    "Escolha timeframes maiores ou iguais ao intervalo principal e múltiplos dele.",
                )
        if spec.required_interval and dataset["interval"] != spec.required_interval:
            raise invalid(
                "interval",
                f"{selected.indicator_id} exige candles de {spec.required_interval}. Crie uma sessão com esse intervalo.",
            )
    return request, source_snapshots
