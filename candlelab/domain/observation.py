"""Observação opcional, isolada por execução, sem dependência de logging ou I/O."""

from contextvars import ContextVar

execution_observer = ContextVar("execution_observer", default=None)


def observe(event, **details):
    observer = execution_observer.get()
    if observer is not None:
        observer(event, **details)


def observe_candle(count, candle):
    if count % 100 == 0:
        observe("progress", count=count, open_time_ms=candle.open_time_ms)
