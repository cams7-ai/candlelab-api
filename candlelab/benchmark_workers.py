"""Compara processos workers em bancos temporários, sem alterar os dados da aplicação."""

import argparse
import json
import hashlib
import logging
import multiprocessing
from queue import Empty
import resource
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from candlelab.application.service import Service
from candlelab.config import Settings
from candlelab.infrastructure.store import MongoStore
from candlelab.schemas import RunRequest
from candlelab.worker import Worker


def consume(settings_data, ready, start, results):
    logging.basicConfig(level=logging.WARNING)
    store = MongoStore(Settings(_env_file=None, **settings_data))
    worker = Worker(store)
    processed = 0
    try:
        store.ping()
        ready.put(None)
        start.wait()
        while worker.once():
            processed += 1
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        results.put(
            {
                "processed": processed,
                "peak_rss_mb": peak / (1024 * 1024 if sys.platform == "darwin" else 1024),
            }
        )
    except Exception as exc:
        ready.put(str(exc))
        results.put({"error": str(exc)})
    finally:
        worker.analysis_cache.close()
        store.client.close()


def run_case(
    settings,
    raw,
    filename,
    symbol,
    interval,
    strategy_id,
    parameters,
    jobs,
    workers,
    repeat,
    timeout_seconds=600,
):
    config = settings.model_copy(
        update={
            "mongo_database": "candlelab_benchmark_" + uuid4().hex,
            "queue_redis_url": "",
            "analysis_cache_enabled": False,
        }
    )
    store = MongoStore(config)
    processes = []
    ctx = multiprocessing.get_context("spawn")
    ready, results, start = ctx.Queue(), ctx.Queue(), ctx.Event()
    try:
        store.indexes()
        service = Service(config, store, None)
        dataset = service.upload(raw, filename, symbol, interval)
        session = store.create_session(
            {
                "name": "Benchmark temporário",
                "dataset_id": dataset["id"],
                "initial_cash": "10000",
                "fee_rate": "0.001",
            }
        )
        request = RunRequest(strategy_id=strategy_id, parameters=parameters)
        for i in range(jobs):
            service.run(session["id"], request, f"benchmark-{i}")
        for _ in range(workers):
            process = ctx.Process(target=consume, args=(config.model_dump(), ready, start, results))
            process.start()
            processes.append(process)
        for _ in processes:
            error = ready.get(timeout=60)
            if error is not None:
                raise RuntimeError(error)
        started = time.perf_counter()
        start.set()
        samples = []
        deadline = time.monotonic() + timeout_seconds
        while len(samples) < len(processes):
            if time.monotonic() >= deadline:
                raise TimeoutError("Benchmark excedeu o limite de tempo desta rodada.")
            try:
                samples.append(results.get(timeout=1))
            except Empty:
                if any(process.exitcode not in (None, 0) for process in processes):
                    raise RuntimeError("Um processo worker terminou inesperadamente.")
        elapsed = time.perf_counter() - started
        for process in processes:
            process.join(timeout=10)
        errors = [sample["error"] for sample in samples if "error" in sample]
        completed = list(store.db.runs.find({"status": "completed"}, {"metrics": 1}))
        if errors or len(completed) != jobs:
            raise RuntimeError(f"Benchmark incompleto: {len(completed)}/{jobs}; erros={errors}")
        return {
            "workers": workers,
            "repeat": repeat,
            "jobs": jobs,
            "candles_per_job": dataset["candle_count"],
            "elapsed_seconds": elapsed,
            "jobs_per_second": jobs / elapsed,
            "sum_worker_peak_rss_mb": sum(sample["peak_rss_mb"] for sample in samples),
            "total_cpu_seconds": sum(run["metrics"]["cpu_seconds"] for run in completed),
            "average_metrics": {
                field: statistics.mean(run["metrics"][field] for run in completed)
                for field in ("read_seconds", "compute_seconds", "write_seconds", "total_seconds")
            },
        }
    finally:
        start.set()
        for process in processes:
            if process.is_alive():
                process.terminate()
            process.join(timeout=10)
            if process.is_alive():
                process.kill()
                process.join()
        ready.close()
        results.close()
        try:
            store.client.drop_database(config.mongo_database)
        finally:
            store.client.close()


def summarize(cases):
    workers = sorted({case["workers"] for case in cases})
    medians = [
        {
            "workers": count,
            "median_jobs_per_second": statistics.median(
                case["jobs_per_second"] for case in cases if case["workers"] == count
            ),
            "median_sum_worker_peak_rss_mb": statistics.median(
                case["sum_worker_peak_rss_mb"] for case in cases if case["workers"] == count
            ),
        }
        for count in workers
    ]
    best = max(item["median_jobs_per_second"] for item in medians)
    recommended = min(
        item["workers"] for item in medians if item["median_jobs_per_second"] >= best * 0.95
    )
    return {"cases": cases, "medians": medians, "recommended_workers": recommended}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path, required=True, help="Dataset JSON Binance representativo"
    )
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4])
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout-seconds", type=float, default=600)
    parser.add_argument("--strategy-id", default="SMA_CROSS@1")
    parser.add_argument(
        "--parameters", default="{}", help="Objeto JSON com parâmetros da estratégia"
    )
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--interval", default="5m")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.workers or min(args.workers) < 1 or max(args.workers) > 32:
        parser.error("--workers deve conter quantidades entre 1 e 32.")
    if args.jobs < max(args.workers) or args.repeats < 1:
        parser.error("--jobs deve ser >= ao maior número de workers e --repeats deve ser >= 1.")
    if not args.timeout_seconds > 0:
        parser.error("--timeout-seconds deve ser positivo.")
    try:
        parameters = json.loads(args.parameters)
    except ValueError:
        parser.error("--parameters deve ser um objeto JSON válido.")
    if not isinstance(parameters, dict):
        parser.error("--parameters deve ser um objeto JSON.")
    settings = Settings()
    raw = args.input.read_bytes()
    cases = []
    choices = sorted(set(args.workers))
    for repeat in range(args.repeats):
        offset = repeat % len(choices)
        for count in choices[offset:] + choices[:offset]:
            cases.append(
                run_case(
                    settings,
                    raw,
                    args.input.name,
                    args.symbol,
                    args.interval,
                    args.strategy_id,
                    parameters,
                    args.jobs,
                    count,
                    repeat + 1,
                    args.timeout_seconds,
                )
            )
    data = summarize(cases)
    data["workload"] = {
        "input_filename": args.input.name,
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "strategy_id": args.strategy_id,
        "parameters": parameters,
        "symbol": args.symbol,
        "interval": args.interval,
        "jobs_per_case": args.jobs,
        "repeats": args.repeats,
        "measured_at": datetime.now(timezone.utc).isoformat(),
    }
    report = json.dumps(data, indent=2)
    if args.output:
        args.output.write_text(report + "\n")
    print(report)


if __name__ == "__main__":
    main()
