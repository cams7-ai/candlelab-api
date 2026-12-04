"""Tempos reais do worker, incluindo leitura preguiçosa dos cursores MongoDB."""

import resource
import sys
import time
from contextlib import contextmanager
from datetime import datetime

from candlelab.schemas import RunMetrics


class RunMeasurements:
    def __init__(self, job):
        self.started = time.perf_counter()
        self.cpu_started = time.process_time()
        self.values = RunMetrics()
        if job.get("first_started_at") and job.get("created_at"):
            self.values.queue_wait_seconds = max(
                0,
                (
                    datetime.fromisoformat(job["first_started_at"])
                    - datetime.fromisoformat(job["created_at"])
                ).total_seconds(),
            )
        self.processed = 0

    @contextmanager
    def stage(self, name):
        started = time.perf_counter()
        read_before = self.values.read_seconds
        try:
            yield
        finally:
            elapsed = time.perf_counter() - started
            if name == "compute_seconds":
                elapsed -= self.values.read_seconds - read_before
            setattr(self.values, name, getattr(self.values, name) + max(0, elapsed))

    def candles(self, source, check, intrabar=False):
        source = iter(source)
        count = 0
        try:
            while True:
                started = time.perf_counter()
                try:
                    candle = next(source)
                except StopIteration:
                    return
                finally:
                    self.values.read_seconds += time.perf_counter() - started
                count += 1
                field = "intrabars_read" if intrabar else "candles_read"
                setattr(self.values, field, getattr(self.values, field) + 1)
                if count % 100 == 0:
                    check()
                yield candle
        finally:
            if hasattr(source, "close"):
                source.close()

    def finish(self):
        self.values.total_seconds = time.perf_counter() - self.started
        self.values.cpu_seconds = time.process_time() - self.cpu_started
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        self.values.worker_peak_rss_mb = peak / (1024 * 1024 if sys.platform == "darwin" else 1024)
        return self.values.model_dump()
