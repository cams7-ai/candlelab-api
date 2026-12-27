"""Orchestrate validated quarterly dataset/session/run creation."""

from datetime import datetime, timezone
from itertools import groupby
import hashlib
from candlelab.domain.errors import invalid
from candlelab.domain.quarterly import quarter, slice_auxiliary
from candlelab.domain.auxiliary_sources import validate_auxiliary_sources
from candlelab.application.run_selection import resolve_run_selection, load_intrabar_source


def create_quarterly(service, session_id, request, key):
    from candlelab.domain.strategies import resolve
    from candlelab.domain.execution_profile import ExecutionProfile, validate_profile_strategy
    from candlelab.schemas import RunRequest

    session = service.store.session(session_id)
    dataset = service.store.dataset(session["dataset_id"])
    selection = resolve_run_selection(service.store, request)
    strategy_id, spec = selection.strategy_id, selection.spec
    parameters = selection.parameters.model_dump()
    primary = list(service.store.candles(dataset["id"]))
    sources = validate_auxiliary_sources(
        strategy_id,
        parameters,
        primary,
        dataset["symbol"],
        coverage_message="A fonte deve cobrir exatamente o dataset pai antes do recorte trimestral.",
    )
    # Auxiliary engines retain their books, maker confirmations, capacity and two legs.
    profile = request.execution
    if profile is not None or not spec.required_data:
        validate_profile_strategy(spec)
        profile = (profile or ExecutionProfile()).model_copy(update={"end_policy": "liquidate"})
    minutes = None
    if profile is not None and profile.intrabar_dataset_id:
        source = load_intrabar_source(
            service.store,
            dataset,
            profile.intrabar_dataset_id,
            message="Intrabarras devem ser de 1m do mesmo ativo.",
        )
        linked, minutes = source.dataset, source.candles
    if request.secondary_signals is not None:
        from candlelab.application.run_selection import prepare_secondary_source

        prepare_secondary_source(service.store, dataset, request.secondary_signals, spec, profile)
    # Validate all groups before publishing any dependent session.
    groups = [(period, list(rows)) for period, rows in groupby(primary, quarter)]
    if not groups or len(groups) > 100:
        raise invalid("dataset", "O lote aceita de 1 a 100 trimestres.")
    prepared = []
    for period, rows in groups:
        sliced_parameters = (
            slice_auxiliary(parameters, {c.open_time_ms for c in rows}) if sources else parameters
        )
        resolve(strategy_id, sliced_parameters)
        prepared.append((period, rows, sliced_parameters))
    instrument = service.settings.instrument(dataset["symbol"], dataset["interval"])
    items = []
    for (year, q), rows, local_parameters in prepared:
        label = f"{year}-Q{q}"
        sliced = service.store.publish_dataset(
            rows,
            instrument,
            dataset["interval"],
            dict(mode="QUARTER_SLICE", parent_dataset_id=dataset["id"], quarter=label),
            preserve_name=True,
        )
        identifier = hashlib.sha256(f"{session_id}:{key}:{label}".encode()).hexdigest()[:32]
        derived = service.store.create_session(
            dict(
                name=f"{session['name'][:180]} · {label}",
                dataset_id=sliced["id"],
                initial_cash=session["initial_cash"],
                fee_rate=session["fee_rate"],
            ),
            identifier=identifier,
        )
        local_profile = profile
        if minutes is not None:
            minute_rows = [
                c
                for c in minutes
                if rows[0].open_time_ms <= c.open_time_ms <= rows[-1].close_time_ms
            ]
            minute_dataset = service.store.publish_dataset(
                minute_rows,
                instrument,
                "1m",
                dict(mode="QUARTER_INTRABAR_SLICE", parent_dataset_id=linked["id"], quarter=label),
                preserve_name=True,
            )
            local_profile = profile.model_copy(update={"intrabar_dataset_id": minute_dataset["id"]})
        if request.secondary_signals is not None:
            service.store.link_visual_source(
                sliced["id"], request.secondary_signals.dataset_id, reused=True
            )
        run = service.run(
            derived["id"],
            RunRequest(
                combination_id=request.combination_id,
                execution=local_profile,
                secondary_signals=request.secondary_signals,
            )
            if request.combination_id and not sources
            else RunRequest(
                strategy_id=strategy_id,
                parameters=local_parameters,
                execution=local_profile,
                auxiliary_filename=request.auxiliary_filename,
                secondary_signals=request.secondary_signals,
            ),
            key,
            liquidate=True,
        )
        month = (q - 1) * 3 + 1
        start = int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp() * 1000)
        end = (
            int(datetime(year + 1, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
            if q == 4
            else int(datetime(year, month + 3, 1, tzinfo=timezone.utc).timestamp() * 1000)
        )
        items.append(
            dict(
                quarter=label,
                partial=rows[0].open_time_ms != start or rows[-1].close_time_ms != end - 1,
                session_id=derived["id"],
                run=run,
            )
        )
    return dict(
        contract="INDEPENDENT_UTC_QUARTERS@1",
        initial_cash_per_session=session["initial_cash"],
        items=items,
    )
