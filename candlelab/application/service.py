import hashlib

from candlelab.infrastructure.job_queue import JobQueue

from candlelab.domain.candles import decode_json, parse_candles
from candlelab.domain.errors import invalid
from candlelab.domain.series import strategy_series
from candlelab.domain.run_policies import analysis_policy, strategy_policy
from candlelab.domain.auxiliary_sources import validate_auxiliary_sources
from candlelab.application.analysis_sources import prepare_analysis, resolve_analysis_window
from candlelab.application.run_selection import resolve_run_selection, load_intrabar_source


class Service:
    def __init__(self, settings, store, binance, queue=None):
        self.settings, self.store, self.binance = settings, store, binance
        self.queue = queue if queue is not None else JobQueue(settings)

    def _enqueue(self, *args, **kwargs):
        run = self.store.create_run(*args, **kwargs)
        if run["status"] == "queued":
            self.queue.notify(run["id"])
        return run

    def upload(self, raw, filename, symbol, interval):
        instrument = self.settings.instrument(symbol, interval)
        if len(raw) > self.settings.max_upload_bytes:
            raise invalid("file", "Tamanho máximo de upload excedido.")
        candles = parse_candles(decode_json(raw), interval, self.settings.max_candles)
        provenance = {
            "mode": "UPLOAD",
            "filename": filename,
            "file_sha256": hashlib.sha256(raw).hexdigest(),
        }
        return self.store.publish_dataset(candles, instrument, interval, provenance)

    def acquire(self, request):
        instrument = self.settings.instrument(request.symbol, request.interval)
        candles, provenance = self.binance.acquire(request)
        return self.store.publish_dataset(candles, instrument, request.interval, provenance)

    def analyze(self, session_id, request, key):
        from candlelab.domain.analysis import ANALYSIS_ID, analysis_metadata

        session = self.store.session(session_id)
        dataset = self.store.dataset(session["dataset_id"])

        window = resolve_analysis_window(self.store, session_id, dataset, request)
        request, source_snapshots = prepare_analysis(self.store, dataset, request, window)
        from candlelab.domain.indicator_normalization import normalize_request

        request, normalization = normalize_request(request)
        if normalization is not None:
            normalization["scope"] = "canonical_write"
        policy = analysis_policy(
            request,
            self.settings.instrument(dataset["symbol"], dataset["interval"]),
            source_snapshots,
        )
        if window:
            import json

            policy["analysis_time_window"] = json.dumps(window, sort_keys=True)
        return self._enqueue(
            session_id,
            ANALYSIS_ID,
            {"indicators_json": request.model_dump_json()},
            key,
            policy,
            series_metadata=analysis_metadata(request),
            kind="analysis",
            indicator_normalization=normalization,
        )

    def run(self, session_id, request, key, *, liquidate=False):
        selection = resolve_run_selection(self.store, request)
        strategy_id, spec, parameters = selection.strategy_id, selection.spec, selection.parameters
        if strategy_id == "ORDER_COMBINATION@1" and request.execution is None:
            raise invalid("execution", "A composição de ordens exige o perfil UNIFORM_SPOT@1.")
        session = self.store.session(session_id)
        dataset = self.store.dataset(session["dataset_id"])
        instrument = self.settings.instrument(dataset["symbol"], dataset["interval"])
        sources = validate_auxiliary_sources(
            strategy_id,
            parameters.model_dump(),
            self.store.candles(dataset["id"]),
            dataset["symbol"],
        )
        policy = strategy_policy(
            strategy_id,
            spec,
            parameters,
            instrument,
            has_auxiliary=bool(sources),
            execution=request.execution,
            liquidate=liquidate,
        )
        if request.execution is not None and request.execution.intrabar_dataset_id:
            source = load_intrabar_source(
                self.store,
                dataset,
                request.execution.intrabar_dataset_id,
                message="Selecione intrabarras de 1m do mesmo ativo.",
            )
            policy["intrabar_dataset_id"] = source.dataset["id"]
            policy["intrabar_content_hash"] = source.dataset["content_hash"]
        if request.secondary_signals is not None:
            from candlelab.application.run_selection import prepare_secondary_source
            from candlelab.domain.secondary_snapshot import SecondarySnapshot

            source = prepare_secondary_source(
                self.store, dataset, request.secondary_signals, spec, request.execution
            )
            from candlelab.domain.candles import INTERVALS

            effective_warmup = parameters.model_dump().get("warmup_bars")
            if effective_warmup is not None and request.secondary_signals.warmup_basis == "primary":
                effective_warmup *= INTERVALS[dataset["interval"]] // INTERVALS[source["interval"]]
            snapshot = SecondarySnapshot.capture(source, request.secondary_signals)
            fast = request.secondary_signals.execute_on_secondary
            policy.update(
                {
                    **snapshot.policy_fields(),
                    "secondary_warmup_basis": request.secondary_signals.warmup_basis,
                    **(
                        {"secondary_effective_warmup_bars": str(effective_warmup)}
                        if effective_warmup is not None
                        else {}
                    ),
                    "secondary_execution_interval": source["interval"]
                    if fast
                    else dataset["interval"],
                    "secondary_pending_policy": "FIRST_SIGNAL_OPPOSITE_CANCEL_RISK_FIRST@1",
                    "secondary_end_policy": "LIQUIDATE_FINAL_SECONDARY_OPEN@1"
                    if fast
                    else "LIQUIDATE_FINAL_PRIMARY_OPEN@1",
                    "engine_version": policy["engine_version"] + "+" + snapshot.contract,
                    "execution_policy": policy["execution_policy"]
                    + "+"
                    + snapshot.execution_contract,
                }
            )
        return self._enqueue(
            session_id,
            strategy_id,
            parameters.model_dump(),
            key,
            policy,
            auxiliary_filename=selection.auxiliary_filename,
            combination_snapshot=selection.combination_snapshot,
            series_metadata=strategy_series(strategy_id, parameters.model_dump()),
        )
