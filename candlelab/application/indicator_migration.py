"""Verified canonical projections for immutable completed analysis runs."""

import hashlib
import json
from itertools import zip_longest

from candlelab.domain.analysis import AnalysisRequest
from candlelab.domain.indicator_normalization import (
    VERSION,
    checksum,
    normalize_request,
    project_request,
    restore_request,
)
from candlelab.domain.indicators.runtime import IndicatorGraph, resolve_indicator
from candlelab.domain.numbers import wire


def verified_projection(store, run):
    request = AnalysisRequest.model_validate_json(run["parameters"]["indicators_json"])
    canonical, record = normalize_request(request)
    if record is None:
        return None
    assert restore_request(canonical, record).model_dump_json() == request.model_dump_json()
    dataset_id = run["session_snapshot"]["dataset_id"]
    dataset = store.dataset(dataset_id)
    if dataset["content_hash"] != run["dataset_snapshot"]["content_hash"]:
        raise ValueError("Dataset divergente do snapshot da execução.")
    changed = {patch["key"] for patch in record["original_selection_patches"]}
    normalized = {item.key: item for item in canonical.indicators}
    readers = []
    for old in request.indicators:
        if old.key not in changed:
            continue
        new = normalized[old.key]
        spec, _ = resolve_indicator(old.indicator_id, old.parameters)
        outputs = old.outputs if old.outputs is not None else spec.outputs
        readers.append(
            (
                old.key,
                outputs,
                IndicatorGraph().prepare(old.indicator_id, old.parameters),
                IndicatorGraph().prepare(new.indicator_id, new.parameters),
            )
        )
    window = json.loads(run["policy"].get("analysis_time_window", "null"))
    candles = (
        store.candles(dataset_id, window["first_open_time_ms"], window["last_open_time_ms"])
        if window
        else store.candles(dataset_id)
    )
    points = store.db.series.find(
        {
            "run_id": run["id"],
            "attempt_id": run["published_attempt_id"],
            "kind": "indicators",
        },
        {"point": 1},
    ).sort("seq", 1)
    result_hash, count = hashlib.sha256(), 0
    for candle, row in zip_longest(candles, points):
        if candle is None or row is None or row["point"]["open_time_ms"] != candle.open_time_ms:
            raise ValueError("Candles e séries publicadas não têm cobertura exata.")
        values = {}
        for key, outputs, old_reader, new_reader in readers:
            old_values, new_values = old_reader(candle), new_reader(candle)
            for output in outputs:
                column = key + "__" + output
                expected, actual = wire(old_values[output]), wire(new_values[output])
                if (
                    column not in row["point"]["values"]
                    or row["point"]["values"][column] != expected
                    or actual != expected
                ):
                    raise ValueError(f"Valor divergente em {column}, candle {candle.open_time_ms}.")
                values[column] = actual
        result_hash.update(
            json.dumps(
                [candle.open_time_ms, values], sort_keys=True, separators=(",", ":")
            ).encode()
        )
        count += 1
    if not count:
        raise ValueError("A execução não tem candles publicados para verificar.")
    return dict(
        record,
        scope="historical_projection",
        original_storage_sha256=checksum(run["parameters"]["indicators_json"]),
        verification=dict(
            candles=count,
            changed_selections=len(readers),
            published_attempt_id=run["published_attempt_id"],
            results_sha256=result_hash.hexdigest(),
        ),
    )


def migrate(store, *, apply=False):
    report = {
        "version": VERSION,
        "database": store.settings.mongo_database,
        "apply": apply,
        "runs": [],
    }
    for run in store.db.runs.find({"kind": "analysis"}).sort("id", 1):
        entry = {"id": run["id"]}
        report["runs"].append(entry)
        if run.get("indicator_normalization") is not None:
            try:
                record = run["indicator_normalization"]
                snapshot = AnalysisRequest.model_validate_json(run["parameters"]["indicators_json"])
                if record.get("scope") == "historical_projection":
                    if (
                        checksum(run["parameters"]["indicators_json"])
                        != record["original_storage_sha256"]
                    ):
                        raise ValueError("Snapshot histórico alterado após a migração.")
                    project_request(snapshot, record)
                elif record.get("scope") == "canonical_write":
                    restore_request(snapshot, record)
                else:
                    raise ValueError("Proveniência desconhecida; registro preservado.")
                entry["status"] = "already_normalized"
            except Exception as exc:
                entry.update(status="blocked", reason=str(exc))
            continue
        if run["status"] != "completed":
            entry["status"] = "skipped_active_or_unfinished"
            continue
        try:
            projection = verified_projection(store, run)
            if projection is None:
                entry["status"] = "unchanged"
                continue
            entry.update(
                status="verified",
                verification=projection["verification"],
                canonical_indicator_ids=projection["canonical_indicator_ids"],
            )
            if apply:
                updated = store.db.runs.update_one(
                    {
                        "id": run["id"],
                        "status": "completed",
                        "published_attempt_id": run["published_attempt_id"],
                        "parameters": run["parameters"],
                        "request_hash": run["request_hash"],
                        "series_metadata": run["series_metadata"],
                        "indicator_normalization": {"$exists": False},
                    },
                    {"$set": {"indicator_normalization": projection}},
                )
                entry["status"] = "migrated" if updated.modified_count else "concurrent_change"
        except Exception as exc:
            entry.update(status="blocked", reason=str(exc))
    report["counts"] = {
        status: sum(item["status"] == status for item in report["runs"])
        for status in sorted({item["status"] for item in report["runs"]})
    }
    return report


def rollback(store):
    count = 0
    for run in store.db.runs.find(
        {
            "indicator_normalization.version": VERSION,
            "indicator_normalization.scope": "historical_projection",
        }
    ):
        record = run["indicator_normalization"]
        if checksum(run["parameters"]["indicators_json"]) != record["original_storage_sha256"]:
            continue
        result = store.db.runs.update_one(
            {
                "id": run["id"],
                "status": "completed",
                "parameters": run["parameters"],
                "indicator_normalization": record,
            },
            {"$unset": {"indicator_normalization": ""}},
        )
        count += result.modified_count
    return count
