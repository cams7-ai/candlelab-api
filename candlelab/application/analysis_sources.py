"""Resolve analysis source snapshots and validate coverage before queueing."""

import json
from candlelab.domain.indicators.intrabar_sources import (
    MINUTE_SOURCE_IDS,
    INTRABAR_IDS,
    validate_intrabar_source,
)
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import wire
from candlelab.domain.indicators.runtime import resolve_indicator


def resolve_analysis_window(store, session_id, dataset, request):
    if not request.time_window_id:
        return None
    window = store.time_window(session_id, request.time_window_id)
    first = last = None
    count = 0
    for candle in store.candles(dataset["id"], window["start_time_ms"], window["end_time_ms"]):
        if first is None:
            first = candle.open_time_ms
        last = candle.open_time_ms
        count += 1
    if not count:
        raise invalid("time_window_id", "A janela selecionada não contém candles desta sessão.")
    return {
        **{
            key: window[key] for key in ("id", "session_id", "name", "start_time_ms", "end_time_ms")
        },
        "first_open_time_ms": first,
        "last_open_time_ms": last,
        "candle_count": count,
    }


def prepare_analysis(store, dataset, request, main_window=None):
    def main_candles():
        if main_window:
            return store.candles(
                dataset["id"], main_window["first_open_time_ms"], main_window["last_open_time_ms"]
            )
        return store.candles(dataset["id"])

    source_snapshots = {}
    for selected in request.indicators:
        bindings = request.dataset_sources.get(selected.key)
        if main_window and selected.indicator_id == "PRIOR_DAY_VOLUME_PROFILE@1" and not bindings:
            raise invalid(
                "dataset_sources",
                "Selecione uma fonte de 1m cobrindo os dias UTC anteriores à janela, inclusive em sessões de 1m.",
            )
        if bindings and selected.indicator_id in MINUTE_SOURCE_IDS:
            from candlelab.domain.indicators.profile_sources import validate_profile_source

            if set(bindings) != {dataset["symbol"]}:
                raise invalid(
                    "dataset_sources", "Escolha uma única fonte de 1m do mesmo ativo da sessão."
                )
            source = store.dataset(bindings[dataset["symbol"]])
            if source["symbol"] != dataset["symbol"] or source["interval"] != "1m":
                raise invalid(
                    "dataset_sources", "O indicador exige uma fonte de 1m do mesmo ativo da sessão."
                )
            if selected.indicator_id in INTRABAR_IDS:
                validate_intrabar_source(
                    store.candles(source["id"]),
                    main_candles(),
                    selected.indicator_id,
                    selected.parameters,
                )
            else:
                profile_candles = store.candles(source["id"])
                if main_window:
                    from candlelab.domain.indicators.session_components import DAY_MS

                    first_day = main_window["first_open_time_ms"] // DAY_MS * DAY_MS
                    last_day = main_window["last_open_time_ms"] // DAY_MS * DAY_MS
                    profile_candles = store.candles(
                        source["id"], first_day - DAY_MS, last_day - 60000
                    )
                validate_profile_source(profile_candles, main_candles(), selected.parameters)
            source_snapshots[selected.key] = {
                dataset["symbol"]: {
                    k: source[k] for k in ["id", "symbol", "interval", "content_hash"]
                }
            }
            continue
        if bindings:
            loaded = {}
            for symbol, dataset_id in bindings.items():
                source = store.dataset(dataset_id)
                if source["symbol"] != symbol or source["interval"] != dataset["interval"]:
                    raise invalid(
                        "dataset_sources",
                        "Ativo/intervalo do vínculo não corresponde ao dataset escolhido.",
                    )
                main_times = {(c.open_time_ms, c.close_time_ms) for c in main_candles()}
                loaded[symbol] = [
                    c
                    for c in store.candles(dataset_id)
                    if (c.open_time_ms, c.close_time_ms) in main_times
                ]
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

            validate_comparison_coverage(resolved, main_candles())
        if hasattr(resolved, "snapshot_json"):
            from candlelab.domain.indicators.external_snapshots import (
                validate_external_coverage,
            )

            validate_external_coverage(
                selected.indicator_id,
                resolved,
                main_candles(),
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
        if (
            selected.indicator_id in MINUTE_SOURCE_IDS
            and dataset["interval"] != "1m"
            and not request.dataset_sources.get(selected.key)
        ):
            raise invalid(
                "dataset_sources",
                "Selecione uma fonte auxiliar de 1m do mesmo ativo com a cobertura necessária ao indicador.",
            )
        if (
            spec.required_interval
            and dataset["interval"] != spec.required_interval
            and not (
                selected.indicator_id in MINUTE_SOURCE_IDS
                and request.dataset_sources.get(selected.key)
            )
        ):
            raise invalid(
                "interval",
                f"{selected.indicator_id} exige candles de {spec.required_interval}. Crie uma sessão com esse intervalo.",
            )
    return request, source_snapshots
