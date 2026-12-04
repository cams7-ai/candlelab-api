"""Mensagens de execução com contexto e progresso limitado por tempo."""

import logging
import time

logger = logging.getLogger("candlelab.worker")


class ExecutionLogger(logging.LoggerAdapter):
    def process(self, msg, kwargs):
        msg, kwargs = super().process(msg, kwargs)
        return (
            f"[execucao={self.extra['run_id']} tentativa={self.extra['attempt_id']} "
            f"estrategia={self.extra['strategy_id']}] {msg}",
            kwargs,
        )


class ExecutionLogs:
    def __init__(self, job, settings):
        self.log = ExecutionLogger(
            logger,
            {
                "run_id": job["id"],
                "attempt_id": job["attempt_id"],
                "strategy_id": job["strategy_id"],
            },
        )
        self.interval = settings.log_progress_seconds
        self.last_progress = time.monotonic()
        self.total = None

    def observe(self, event, **details):
        if event == "progress":
            current = time.monotonic()
            if current - self.last_progress >= self.interval:
                self.last_progress = current
                count = details["count"]
                if self.total:
                    self.log.info(
                        "Progresso do cálculo: %s/%s candles (%.1f%%); última abertura=%s.",
                        count,
                        self.total,
                        count / self.total * 100,
                        details["open_time_ms"],
                    )
                else:
                    self.log.info("Progresso do cálculo: %s candles processados.", count)
        elif event == "indicator":
            self.log.info(
                "Iniciando cálculo do indicador %s; primeira abertura=%s.",
                details["indicator_id"],
                details["open_time_ms"],
            )
            self.parameters(f"Indicador {details['indicator_id']}", details["parameters"])
        elif event == "signal":
            self.log.debug(
                "Sinal da estratégia: lado=%s motivo=%s abertura=%s.",
                details["side"],
                details["reason"],
                details["open_time_ms"],
            )

    def parameters(self, label, parameters):
        if self.log.isEnabledFor(logging.DEBUG):
            if hasattr(parameters, "model_dump"):
                parameters = parameters.model_dump()
            compact = {
                key: f"<{len(value)} caracteres>"
                if isinstance(value, str) and len(value) > 200
                else value
                for key, value in parameters.items()
            }
            self.log.debug("%s; parâmetros=%s.", label, compact)
