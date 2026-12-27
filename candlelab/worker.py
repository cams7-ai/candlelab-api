import json
import logging
import signal
import threading
import time
from decimal import Decimal

from pymongo.errors import PyMongoError

from candlelab.config import Settings
from candlelab.domain.engine import simulate
from candlelab.domain.indicators.intrabar_sources import MINUTE_SOURCE_IDS
from candlelab.domain.errors import AppError
from candlelab.infrastructure.store import MongoStore
from candlelab.infrastructure.job_queue import JobQueue
from candlelab.infrastructure.execution_logging import ExecutionLogs
from candlelab.domain.observation import execution_observer
from candlelab.infrastructure.analysis_cache import AnalysisCache
from candlelab.infrastructure.run_metrics import RunMeasurements

logger = logging.getLogger(__name__)


class Worker:
    def __init__(self, store, analysis_cache=None):
        self.store = store
        self.analysis_cache = (
            analysis_cache if analysis_cache is not None else AnalysisCache(store.settings)
        )

    def once(self):
        job = self.store.claim()
        if not job:
            return False
        started = time.monotonic()
        measurements = RunMeasurements(job)
        reports = ExecutionLogs(job, self.store.settings)
        log = reports.log
        log.info(
            "Iniciando tarefa; tipo=%s sessão=%s.", job.get("kind", "backtest"), job["session_id"]
        )
        stopped = threading.Event()
        lost = threading.Event()

        def heartbeat():
            while not stopped.wait(self.store.settings.lease_seconds / 3):
                try:
                    self.store.renew(job)
                except (AppError, PyMongoError):
                    log.warning(
                        "Não foi possível renovar a posse da tarefa; interrompendo execução."
                    )
                    lost.set()
                    return

        next_control = 0
        next_progress = time.monotonic() + self.store.settings.log_progress_seconds

        def check(force=False):
            nonlocal next_control
            current = time.monotonic()
            if force or lost.is_set() or current >= next_control:
                self.store.ensure_active(job)
                next_control = current + self.store.settings.cancel_check_seconds
            if lost.is_set():
                raise AppError("LEASE_LOST", "Posse da tarefa perdida.", status=409)

        def observe(event, **details):
            nonlocal next_progress
            reports.observe(event, **details)
            if event == "progress":
                measurements.processed = details["count"]
                check()
                current = time.monotonic()
                if current >= next_progress:
                    next_progress = current + self.store.settings.log_progress_seconds
                    try:
                        self.store.update_progress(job, measurements.processed)
                    except PyMongoError:
                        log.debug("Não foi possível atualizar o progresso no MongoDB.")

        token = execution_observer.set(observe)
        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            with measurements.stage("prepare_seconds"):
                session = job["session_snapshot"]
                log.info("Preparando leitura dos candles; dataset=%s.", session["dataset_id"])
                dataset = self.store.dataset(session["dataset_id"])
                primary_dataset = dataset
                reports.total = dataset["candle_count"]
                log.info("Dataset disponível; candles=%s.", reports.total)
                reports.parameters("Configuração da estratégia/análise", job["parameters"])
                runner = simulate
                extra = {}
                main_window = None
                if job.get("kind") == "analysis":
                    from candlelab.domain.analysis import AnalysisRequest

                    request = AnalysisRequest.model_validate_json(
                        job["parameters"]["indicators_json"]
                    )
                    main_window = (
                        json.loads(job["policy"]["analysis_time_window"])
                        if job["policy"].get("analysis_time_window")
                        else None
                    )
                    if request.time_window_id and (
                        not main_window or main_window["id"] != request.time_window_id
                    ):
                        raise AppError(
                            "INVALID_SNAPSHOT",
                            "O snapshot da janela de processamento está ausente ou divergente.",
                            status=409,
                        )
                    if main_window:
                        reports.total = main_window["candle_count"]
                    snapshots = json.loads(job["policy"].get("analysis_sources", "{}"))
                    sources = {}
                    for selected in request.indicators:
                        if selected.indicator_id not in MINUTE_SOURCE_IDS:
                            continue
                        bindings = request.dataset_sources.get(selected.key)
                        if not bindings:
                            continue
                        snapshot = snapshots.get(selected.key, {}).get(primary_dataset["symbol"])
                        source_id = bindings.get(primary_dataset["symbol"])
                        source = self.store.dataset(source_id)
                        if (
                            not snapshot
                            or source["id"] != snapshot["id"]
                            or source["content_hash"] != snapshot["content_hash"]
                            or source["symbol"] != primary_dataset["symbol"]
                            or source["interval"] != "1m"
                        ):
                            raise AppError(
                                "SOURCE_CHANGED",
                                "A fonte auxiliar de 1m não corresponde ao snapshot.",
                                status=409,
                            )
                        source_candles = self.store.candles(source_id)
                        if main_window and selected.indicator_id == "PRIOR_DAY_VOLUME_PROFILE@1":
                            from candlelab.domain.indicators.session_components import DAY_MS

                            first_day = main_window["first_open_time_ms"] // DAY_MS * DAY_MS
                            last_day = main_window["last_open_time_ms"] // DAY_MS * DAY_MS
                            source_candles = self.store.candles(
                                source_id, first_day - DAY_MS, last_day - 60000
                            )
                        sources[selected.key] = measurements.candles(
                            source_candles, check, intrabar=True
                        )
                    if sources:
                        extra["analysis_sources"] = sources
                if job["policy"].get("forced_end_policy"):
                    extra["end_policy"] = job["policy"]["forced_end_policy"]
                if job["policy"].get("execution_profile"):
                    from candlelab.domain.execution_profile import simulate_profile

                    runner = simulate_profile
                    extra["profile"] = json.loads(job["policy"]["execution_profile"])
                    extra["apply_daily_risk"] = (
                        job["policy"].get("strategy_risk_policy") == "DAILY_UTC_LOSS@1"
                    )
                    linked = job["policy"].get("intrabar_dataset_id")
                    if linked:
                        log.info("Preparando leitura dos candles intrabar; dataset=%s.", linked)
                        dataset = self.store.dataset(linked)
                        if dataset["content_hash"] != job["policy"]["intrabar_content_hash"]:
                            raise AppError(
                                "SOURCE_CHANGED",
                                "O snapshot intrabar não corresponde à fonte.",
                                status=409,
                            )
                        extra["intrabars"] = measurements.candles(
                            self.store.candles(linked), check, intrabar=True
                        )
                if job["policy"].get("secondary_dataset_id"):
                    from candlelab.domain.secondary_signals import simulate_secondary
                    from candlelab.domain.secondary_snapshot import SecondarySnapshot

                    snapshot = SecondarySnapshot.from_policy(job["policy"])
                    source = self.store.dataset(snapshot.config.dataset_id)
                    snapshot.validate_source(source)
                    extra["base_runner"] = runner
                    extra["secondary_config"] = snapshot.config.model_dump()
                    extra["secondary_contract"] = snapshot.contract
                    extra["secondary_candles"] = measurements.candles(
                        self.store.candles(source["id"]), check, intrabar=True
                    )
                    reports.total = source["candle_count"]
                    runner = simulate_secondary
            log.info(
                "Lendo candles e calculando indicadores%s; motor=%s.",
                " com avaliação da estratégia" if job.get("kind") != "analysis" else " da análise",
                getattr(runner, "__name__", type(runner).__name__),
            )
            check(force=True)
            result = None
            cache_key = None
            if job.get("kind") == "analysis" and self.analysis_cache.client is not None:
                with measurements.stage("cache_seconds"):
                    cache_key = self.analysis_cache.key(job, primary_dataset)
                    result = self.analysis_cache.get(cache_key, reports.total)
                measurements.values.analysis_cache_hit = result is not None
                log.info(
                    "Cache de análise: %s.",
                    "reutilizado" if result is not None else "não encontrado",
                )
            if result is None:
                with measurements.stage("compute_seconds"):
                    result = runner(
                        measurements.candles(
                            self.store.candles(
                                session["dataset_id"],
                                main_window["first_open_time_ms"],
                                main_window["last_open_time_ms"],
                            )
                            if main_window
                            else self.store.candles(session["dataset_id"]),
                            check,
                        ),
                        job["strategy_id"],
                        job["parameters"],
                        Decimal(session["initial_cash"]),
                        Decimal(session["fee_rate"]),
                        Decimal(job["policy"]["quantity_step"]),
                        heartbeat=check,
                        **extra,
                    )
                check(force=True)
                if cache_key is not None:
                    with measurements.stage("cache_seconds"):
                        self.analysis_cache.put(cache_key, result)
            measurements.processed = len(result["indicators"])
            check(force=True)
            log.info(
                "Cálculo concluído; candles=%s eventos=%s; duração=%.2f segundos.",
                len(result["indicators"]),
                len(result["events"]),
                time.monotonic() - started,
            )
            log.info("Gravando séries e publicando resultados no MongoDB.")
            with measurements.stage("write_seconds"):
                if not self.store.save_results(job, result):
                    self.store.ensure_active(job)
                    raise AppError("LEASE_LOST", "Posse da tarefa perdida.", status=409)
            log.info(
                "Execução %s concluída em %.2f segundos.", job["id"], time.monotonic() - started
            )
        except AppError as exc:
            log.warning("Execução interrompida; código=%s mensagem=%s.", exc.code, str(exc))
            if exc.code == "RUN_CANCELLED":
                self.store.db.series.delete_many(
                    {"run_id": job["id"], "attempt_id": job["attempt_id"]}
                )
            elif exc.code != "LEASE_LOST":
                self.store.fail(job, exc.body())
        except Exception:
            log.exception("Falha na execução %s", job["id"])
            # Conditional fencing prevents an old attempt from failing a newer task.
            try:
                self.store.fail(
                    job,
                    {
                        "error": {
                            "code": "RUN_FAILED",
                            "message": "Falha ao processar execução. Consulte os logs do worker.",
                            "details": [],
                        }
                    },
                )
            except PyMongoError:
                log.exception("MongoDB indisponível; tarefa será recuperada após expirar a posse.")
        finally:
            stopped.set()
            thread.join(timeout=2)
            execution_observer.reset(token)
            metrics = measurements.finish()
            try:
                self.store.update_metrics(job, metrics, measurements.processed)
            except PyMongoError:
                log.warning("Não foi possível persistir as métricas desta tentativa.")
            log.info(
                "Tempos: leitura=%.3fs cálculo=%.3fs gravação=%.3fs cache=%.3fs total=%.3fs; pico de memória do processo=%.1f MiB.",
                metrics["read_seconds"],
                metrics["compute_seconds"],
                metrics["write_seconds"],
                metrics["cache_seconds"],
                metrics["total_seconds"],
                metrics["worker_peak_rss_mb"],
            )
        return True


def run_loop(worker, queue, stop):
    while not stop.is_set():
        try:
            if not worker.once():
                queue.wait(stop)
        except PyMongoError:
            logger.exception("MongoDB indisponível; nova tentativa em breve.")
            stop.wait(worker.store.settings.poll_seconds)


def main():
    settings = Settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logger.info("Iniciando worker e conectando ao MongoDB.")
    store = MongoStore(settings)
    store.indexes()
    worker = Worker(store)
    queue = JobQueue(settings)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    logger.info("Worker pronto; aguardando tarefas.")
    try:
        run_loop(worker, queue, stop)
    finally:
        queue.close()
        worker.analysis_cache.close()
        store.client.close()
    logger.info("Worker encerrado.")


if __name__ == "__main__":
    main()
