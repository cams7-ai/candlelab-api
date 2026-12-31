"""MongoDB é a fonte de verdade; snapshots imutáveis e leases com fencing."""

import hashlib
import json
import os
import socket
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from pymongo import ASCENDING, MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError

from candlelab.domain.secondary_snapshot import SecondarySnapshot
from candlelab.domain.candles import MAX_TIME_MS, Candle, content_hash
from candlelab.domain.errors import AppError, invalid
from candlelab.domain.configuration_usage import configuration_usage
from candlelab.domain.dataset_names import dataset_name


def now():
    return datetime.now(timezone.utc)


def clean(doc):
    return {k: v for k, v in doc.items() if k != "_id"}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class MongoStore:
    def __init__(self, settings, db=None):
        self.settings = settings
        self.client = (
            None
            if db is not None
            else MongoClient(
                settings.mongo_uri, serverSelectionTimeoutMS=3000, tz_aware=True, connect=False
            )
        )
        self.db = db if db is not None else self.client[settings.mongo_database]

    def indexes(self):
        self.db.visual_sources.create_index("main_id")
        self.db.visual_sources.create_index("auxiliary_id")
        self.db.sessions.create_index("visual_dataset_id")
        self.db.spot_observations.create_index(
            [("mode", 1), ("symbol", 1), ("method", 1), ("provider_id", 1), ("open_time_ms", 1)],
            unique=True,
        )
        self.db.arbitrage_observations.create_index(
            [("mode", 1), ("symbol", 1), ("method", 1), ("provider_id", 1), ("open_time_ms", 1)],
            unique=True,
        )
        self.db.external_sources.create_index("id", unique=True)
        self.db.external_sources.create_index([("indicator_id", 1), ("symbol", 1), ("id", 1)])
        self.db.datasets.create_index(
            [("source", 1), ("symbol", 1), ("interval", 1), ("content_hash", 1)], unique=True
        )
        self.db.datasets.create_index([("status", 1), ("id", 1)])
        self.db.candles.create_index([("dataset_id", 1), ("open_time_ms", 1)], unique=True)
        self.db.acquisitions.create_index([("dataset_id", 1), ("acquired_at", 1)])
        self.db.sessions.create_index("id", unique=True)
        self.db.session_time_windows.create_index("id", unique=True)
        self.db.session_time_windows.create_index([("session_id", 1), ("id", 1)])
        self.db.session_time_windows.create_index(
            [("session_id", 1), ("start_time_ms", 1), ("end_time_ms", 1)]
        )
        self.db.strategy_combinations.create_index("id", unique=True)
        self.db.strategy_combinations.create_index("name_key", unique=True)
        self.db.runs.create_index("id", unique=True)
        self.db.runs.create_index([("session_id", 1), ("id", 1)])
        self.db.runs.create_index(
            [("session_id", 1), ("idempotency_key", 1)],
            unique=True,
            partialFilterExpression={"idempotency_key": {"$type": "string"}},
        )
        self.db.runs.create_index([("status", 1), ("lease_until", 1)])
        self.db.runs.create_index([("status", 1), ("created_at", 1), ("id", 1)])
        self.db.series.create_index(
            [("run_id", 1), ("attempt_id", 1), ("kind", 1), ("open_time_ms", 1), ("seq", 1)],
            unique=True,
        )

    def ping(self):
        self.db.command("ping")

    def publish_dataset(self, candles, instrument, interval, provenance, preserve_name=False):
        query = provenance.get("query", {})
        name = (
            provenance.get("filename") if provenance.get("mode") == "UPLOAD" else None
        ) or dataset_name(
            instrument.symbol,
            interval,
            query.get("startTime", candles[0].open_time_ms),
            query.get("endTime", candles[-1].open_time_ms),
        )
        hashed = content_hash(candles)
        identity = {
            "source": "BINANCE_SPOT",
            "symbol": instrument.symbol,
            "interval": interval,
            "content_hash": hashed,
        }
        dataset_id = digest(identity)
        document = {
            "_id": dataset_id,
            "id": dataset_id,
            **identity,
            "base_asset": instrument.base_asset,
            "quote_asset": instrument.quote_asset,
            "display_symbol": f"{instrument.base_asset}/{instrument.quote_asset}",
            "candle_count": len(candles),
            "first_open_time_ms": candles[0].open_time_ms,
            "last_open_time_ms": candles[-1].open_time_ms,
            "status": "importing",
            "imported_at": now().isoformat(),
        }
        try:
            self.db.datasets.update_one(
                {"_id": dataset_id},
                {
                    "$setOnInsert": document,
                    **(
                        {"$set": {"name": name}}
                        if not preserve_name
                        or not self.db.datasets.find_one({"_id": dataset_id, "status": "ready"})
                        else {}
                    ),
                },
                upsert=True,
            )
        except DuplicateKeyError:
            pass
        # Immutable content yields deterministic row IDs. Concurrent writers can safely resume
        # identical batches; no writer deletes rows that another writer may have published.
        if self.db.datasets.find_one({"_id": dataset_id})["status"] != "published":
            for offset in range(0, len(candles), self.settings.batch_size):
                docs = [
                    {
                        "_id": f"{dataset_id}:{c.open_time_ms}",
                        "dataset_id": dataset_id,
                        **c.document(),
                    }
                    for c in candles[offset : offset + self.settings.batch_size]
                ]
                from pymongo.errors import BulkWriteError

                try:
                    self.db.candles.insert_many(docs, ordered=False)
                except BulkWriteError as exc:
                    if exc.details.get("writeConcernErrors") or any(
                        e["code"] != 11000 for e in exc.details.get("writeErrors", [])
                    ):
                        raise
            if self.db.candles.count_documents({"dataset_id": dataset_id}) != len(candles):
                raise AppError(
                    "IMPORT_INCOMPLETE", "Importação incompleta; repita para retomar.", status=503
                )
            self.db.datasets.update_one(
                {"_id": dataset_id, "status": "importing"}, {"$set": {"status": "published"}}
            )
        self.db.acquisitions.insert_one(
            {
                "_id": uuid4().hex,
                "dataset_id": dataset_id,
                "acquired_at": now().isoformat(),
                **provenance,
            }
        )
        return self.dataset(dataset_id)

    def dataset(self, dataset_id):
        doc = self.db.datasets.find_one({"id": dataset_id, "status": "published"})
        if not doc:
            raise AppError("NOT_FOUND", "Dataset não encontrado.", status=404)
        return clean(doc)

    def dataset_page(self, limit, cursor=None, *, include_links=False):
        page = self.page("datasets", {"status": "published"}, limit, cursor)
        if not include_links or not page["items"]:
            return page
        ids = [item["id"] for item in page["items"]]
        links = list(
            self.db.visual_sources.find(
                {
                    "$or": [
                        {"main_id": {"$in": ids}},
                        {"auxiliary_id": {"$in": ids}},
                    ]
                }
            )
        )
        endpoints = {link[key] for link in links for key in ("main_id", "auxiliary_id")}
        published = {
            item["id"]
            for item in self.db.datasets.find(
                {"id": {"$in": list(endpoints)}, "status": "published"}, {"id": 1}
            )
        }
        sources = {}
        secondary_ids = set()
        for link in links:
            if link["main_id"] in published and link["auxiliary_id"] in published:
                sources.setdefault(link["main_id"], set()).add(link["auxiliary_id"])
                secondary_ids.add(link["auxiliary_id"])
        page["items"] = [
            dict(
                item,
                secondary_source_ids=sorted(sources.get(item["id"], set())),
                is_secondary=item["id"] in secondary_ids,
            )
            for item in page["items"]
        ]
        return page

    def secondary_dataset_usage(self, dataset_id):
        sessions = list(
            self.db.sessions.find(
                {"$or": [{"dataset_id": dataset_id}, {"visual_dataset_id": dataset_id}]}
            )
        )
        session_ids = [item["id"] for item in sessions]
        runs = {
            item["id"]: item
            for item in self.db.runs.find(
                {
                    "$or": [
                        {"session_id": {"$in": session_ids}},
                        {"dataset_snapshot.id": dataset_id},
                        {"session_snapshot.dataset_id": dataset_id},
                        {"session_snapshot.visual_dataset_id": dataset_id},
                        {"policy.intrabar_dataset_id": dataset_id},
                        {"policy.secondary_dataset_id": dataset_id},
                    ]
                }
            )
        }
        for run in self.db.runs.find({"policy.analysis_sources": {"$exists": True}}):
            snapshots = json.loads(run["policy"]["analysis_sources"])
            if any(
                source["id"] == dataset_id
                for sources in snapshots.values()
                for source in sources.values()
            ):
                runs[run["id"]] = run
        return {
            "runs": [
                {key: run.get(key) for key in ("id", "session_id", "status")}
                for run in runs.values()
            ],
            "primary_sessions": [
                {"id": item["id"], "name": item["name"]}
                for item in sessions
                if item["dataset_id"] == dataset_id
            ],
        }

    def _assert_dataset_unused(self, dataset_id, *, allow_visual_sessions=False):
        if allow_visual_sessions and self.secondary_dataset_usage(dataset_id)["runs"]:
            raise AppError(
                "DATASET_IN_USE",
                "Candles secundários vinculados a processamentos não podem ser excluídos.",
                status=409,
            )
        for run in self.db.runs.find(
            {"policy.analysis_sources": {"$exists": True}}, {"policy.analysis_sources": 1}
        ):
            snapshots = json.loads(run["policy"]["analysis_sources"])
            if any(
                source["id"] == dataset_id
                for sources in snapshots.values()
                for source in sources.values()
            ):
                raise AppError(
                    "DATASET_IN_USE",
                    "Fontes auxiliares vinculadas a análises não podem ser excluídas.",
                    status=409,
                )
        if self.db.runs.find_one(
            {
                "$or": [
                    {"policy.intrabar_dataset_id": dataset_id},
                    {"policy.secondary_dataset_id": dataset_id},
                ]
            }
        ):
            raise AppError(
                "DATASET_IN_USE",
                "Intrabarras vinculadas a processamentos não podem ser excluídas.",
                status=409,
            )
        sessions = list(
            self.db.sessions.find(
                (
                    {"dataset_id": dataset_id}
                    if allow_visual_sessions
                    else {"$or": [{"dataset_id": dataset_id}, {"visual_dataset_id": dataset_id}]}
                ),
                {"_id": 0, "id": 1, "name": 1},
            )
        )
        if sessions:
            raise AppError(
                "DATASET_IN_USE",
                "Este conjunto de candles não pode ser excluído: existem sessões vinculadas.",
                details=[
                    {
                        "field": "dataset_id",
                        "reason": "Remova as sessões vinculadas antes de excluir os candles.",
                        "sessions": sessions,
                    }
                ],
                status=409,
            )

    def delete_dataset(self, dataset_id, *, allow_visual_sessions=False):
        if not self.db.datasets.find_one({"id": dataset_id}):
            raise AppError("NOT_FOUND", "Dataset não encontrado.", status=404)
        self._assert_dataset_unused(dataset_id, allow_visual_sessions=allow_visual_sessions)
        dataset = self.db.datasets.find_one_and_update(
            {"id": dataset_id}, {"$set": {"status": "deleting"}}
        )
        if not dataset:
            raise AppError("NOT_FOUND", "Dataset não encontrado.", status=404)
        try:
            # Fence new sessions, then recheck sessions that raced with the first check.
            self._assert_dataset_unused(dataset_id, allow_visual_sessions=allow_visual_sessions)
        except Exception:
            self.db.datasets.update_one(
                {"id": dataset_id, "status": "deleting"},
                {"$set": {"status": dataset["status"]}},
            )
            raise
        if allow_visual_sessions:
            self.db.sessions.update_many(
                {"visual_dataset_id": dataset_id}, {"$set": {"visual_dataset_id": None}}
            )
        self.db.candles.delete_many({"dataset_id": dataset_id})
        self.db.acquisitions.delete_many({"dataset_id": dataset_id})
        self.db.visual_sources.delete_many(
            {"$or": [{"main_id": dataset_id}, {"auxiliary_id": dataset_id}]}
        )
        self.db.datasets.delete_one({"id": dataset_id, "status": "deleting"})

    def candles(self, dataset_id, start_time_ms=None, end_time_ms=None):
        query = {"dataset_id": dataset_id}
        bounds = {}
        if start_time_ms is not None:
            bounds["$gte"] = start_time_ms
        if end_time_ms is not None:
            bounds["$lte"] = end_time_ms
        if bounds:
            query["open_time_ms"] = bounds
        for doc in self.db.candles.find(query).sort("open_time_ms", ASCENDING):
            yield Candle.from_document(doc)

    def combination(self, combination_id):
        doc = self.db.strategy_combinations.find_one({"id": combination_id})
        if not doc:
            raise AppError("NOT_FOUND", "Combinação não encontrada.", status=404)
        return {k: v for k, v in doc.items() if k not in ("_id", "name_key")}

    def combinations(self):
        return [
            {k: v for k, v in doc.items() if k not in ("_id", "name_key")}
            for doc in self.db.strategy_combinations.find().sort("name_key", ASCENDING)
        ]

    def save_combination(self, data, combination_id=None):
        if combination_id is not None:
            self.combination(combination_id)
        doc = {**data, "id": combination_id or uuid4().hex, "name_key": data["name"].casefold()}
        try:
            if combination_id is None:
                self.db.strategy_combinations.insert_one(doc.copy())
            elif not self.db.strategy_combinations.replace_one(
                {"id": combination_id}, doc.copy()
            ).matched_count:
                raise AppError("NOT_FOUND", "Combinação não encontrada.", status=404)
        except DuplicateKeyError:
            raise AppError(
                "DUPLICATE_NAME", "Já existe uma combinação com esse nome.", status=409
            ) from None
        return {k: v for k, v in doc.items() if k != "name_key"}

    def delete_combination(self, combination_id):
        target = self.combination(combination_id)
        configuration = target["kind"] == "strategy"
        noun = "configuração" if configuration else "combinação"
        usage = configuration_usage(
            target,
            self.db.strategy_combinations.find(
                {"kind": "custom"}, {"id": 1, "name": 1, "members": 1}
            ),
            self.db.runs.find(
                {"combination_snapshot": {"$ne": None}},
                {"id": 1, "combination_snapshot": 1},
            ),
        )
        if any(usage.values()):
            raise AppError(
                "CONFIGURATION_IN_USE" if configuration else "COMBINATION_IN_USE",
                f"Esta {noun} não pode ser excluída: existem vínculos ou cópias "
                "cuja origem não pode ser descartada.",
                details=[
                    {
                        "field": "combination_id",
                        "reason": f"Remova os vínculos antes de excluir a {noun}. "
                        "Cópias sem identificador de origem exigem revisão.",
                        **usage,
                    }
                ],
                status=409,
            )
        if not self.db.strategy_combinations.delete_one({"id": combination_id}).deleted_count:
            raise AppError("NOT_FOUND", "Combinação não encontrada.", status=404)

    def session(self, session_id):
        doc = self.db.sessions.find_one({"id": session_id, "deleting": {"$ne": True}})
        if not doc:
            raise AppError("NOT_FOUND", "Sessão não encontrada.", status=404)
        return clean(doc)

    def _assert_session_unused(self, session_id):
        runs = list(self.db.runs.find({"session_id": session_id}, {"_id": 0, "id": 1, "status": 1}))
        if runs:
            raise AppError(
                "SESSION_IN_USE",
                "Esta sessão não pode ser excluída: existem processamentos vinculados.",
                details=[
                    {
                        "field": "session_id",
                        "reason": "Remova os processamentos antes de excluir a sessão.",
                        "runs": runs,
                    }
                ],
                status=409,
            )

    def delete_session(self, session_id):
        if not self.db.sessions.find_one({"id": session_id}):
            raise AppError("NOT_FOUND", "Sessão não encontrada.", status=404)
        self._assert_session_unused(session_id)
        session = self.db.sessions.find_one_and_update(
            {"id": session_id}, {"$set": {"deleting": True}}
        )
        if not session:
            raise AppError("NOT_FOUND", "Sessão não encontrada.", status=404)
        try:
            # Fence new runs, then catch insertions that raced with the first check.
            self._assert_session_unused(session_id)
        except Exception:
            restore = (
                {"$set": {"deleting": session["deleting"]}}
                if "deleting" in session
                else {"$unset": {"deleting": ""}}
            )
            self.db.sessions.update_one({"id": session_id, "deleting": True}, restore)
            raise
        self.db.session_time_windows.delete_many({"session_id": session_id})
        self.db.sessions.delete_one({"id": session_id, "deleting": True})

    def create_time_window(self, session_id, data):
        session = self.session(session_id)
        if not self.db.candles.find_one(
            {
                "dataset_id": session["dataset_id"],
                "open_time_ms": {"$gte": data["start_time_ms"], "$lte": data["end_time_ms"]},
            },
            {"_id": 1},
        ):
            raise invalid("start_time_ms", "Nenhum candle disponível no intervalo informado.")
        identity = {
            "session_id": session_id,
            "start_time_ms": data["start_time_ms"],
            "end_time_ms": data["end_time_ms"],
        }
        if self.db.session_time_windows.find_one(identity, {"_id": 1}):
            raise self._time_window_exists()
        doc = {"id": uuid4().hex, "session_id": session_id, **data, "created_at": now().isoformat()}
        try:
            # The unique MongoDB primary key prevents simultaneous inserts of the
            # same interval. The lookup above also recognizes older random _ids,
            # preserving existing duplicates without a destructive migration.
            self.db.session_time_windows.insert_one({"_id": digest(identity), **doc})
        except DuplicateKeyError:
            raise self._time_window_exists() from None
        try:
            # A session may be deleted between validation and insertion.
            self.session(session_id)
        except AppError:
            self.db.session_time_windows.delete_one({"id": doc["id"]})
            raise
        return doc

    @staticmethod
    def _time_window_exists():
        return AppError(
            "TIME_WINDOW_EXISTS",
            "Já existe uma janela com este intervalo nesta sessão.",
            status=409,
        )

    def time_window(self, session_id, window_id):
        self.session(session_id)
        doc = self.db.session_time_windows.find_one({"id": window_id, "session_id": session_id})
        if not doc:
            raise AppError("NOT_FOUND", "Janela de tempo não encontrada nesta sessão.", status=404)
        return clean(doc)

    def delete_time_window(self, session_id, window_id):
        self.session(session_id)
        if not self.db.session_time_windows.delete_one(
            {"id": window_id, "session_id": session_id}
        ).deleted_count:
            raise AppError("NOT_FOUND", "Janela de tempo não encontrada nesta sessão.", status=404)

    def validate_visual_source(self, main_id, auxiliary_id):
        from candlelab.domain.visual_candles import validate_visual_candles

        main, auxiliary = self.dataset(main_id), self.dataset(auxiliary_id)
        validate_visual_candles(main, auxiliary, self.candles(main_id), self.candles(auxiliary_id))
        return auxiliary

    def _visual_source_reused(self, main_id, auxiliary_id, link):
        if "reused" in link:
            return link["reused"]
        from candlelab.domain.candles import INTERVALS

        main, auxiliary = self.dataset(main_id), self.dataset(auxiliary_id)
        if (
            auxiliary["first_open_time_ms"] < main["first_open_time_ms"]
            or auxiliary["last_open_time_ms"] + INTERVALS[auxiliary["interval"]]
            > main["last_open_time_ms"] + INTERVALS[main["interval"]]
            or auxiliary.get("imported_at", "") < main.get("imported_at", "")
        ):
            return True
        # Old links without provenance cannot safely authorize physical deletion.
        return None

    def link_visual_source(self, main_id, auxiliary_id, reused=None):
        auxiliary = self.validate_visual_source(main_id, auxiliary_id)
        key = digest({"main": main_id, "auxiliary": auxiliary_id})
        self.db.visual_sources.update_one(
            {"_id": key},
            {
                "$setOnInsert": {
                    "main_id": main_id,
                    "auxiliary_id": auxiliary_id,
                    "reused": reused
                    if reused is not None
                    else bool(self._visual_source_reused(main_id, auxiliary_id, {})),
                    "linked_at": now().isoformat(),
                }
            },
            upsert=True,
        )
        try:
            self.dataset(main_id)
            self.dataset(auxiliary_id)
        except AppError:
            self.db.visual_sources.delete_one({"_id": key})
            raise
        return auxiliary

    def visual_source_usage(self, main_id, auxiliary_id):
        self.dataset(main_id)
        self.dataset(auxiliary_id)
        link = self.db.visual_sources.find_one({"main_id": main_id, "auxiliary_id": auxiliary_id})
        if not link:
            raise AppError("NOT_FOUND", "Vínculo secundário não encontrado.", status=404)
        reused = self._visual_source_reused(main_id, auxiliary_id, link)
        shared = bool(
            self.db.visual_sources.find_one(
                {"auxiliary_id": auxiliary_id, "main_id": {"$ne": main_id}}
            )
        )
        return {
            **self.secondary_dataset_usage(auxiliary_id),
            "reused": reused,
            "unlink_only": reused is not False or shared,
            "shared": shared,
        }

    def delete_visual_source(self, main_id, auxiliary_id):
        usage = self.visual_source_usage(main_id, auxiliary_id)
        if usage["unlink_only"]:
            self.db.visual_sources.delete_one({"main_id": main_id, "auxiliary_id": auxiliary_id})
            return
        self.delete_dataset(auxiliary_id, allow_visual_sessions=True)

    def visual_sources(self, main_id):
        ids = [s["auxiliary_id"] for s in self.db.visual_sources.find({"main_id": main_id})]
        return [
            clean(d) for d in self.db.datasets.find({"id": {"$in": ids}, "status": "published"})
        ]

    def create_session(self, data, identifier=None):
        self.dataset(data["dataset_id"])
        if data.get("visual_dataset_id"):
            self.validate_visual_source(data["dataset_id"], data["visual_dataset_id"])
        doc = {"id": identifier or uuid4().hex, **data}
        try:
            self.db.sessions.insert_one(doc.copy())
        except DuplicateKeyError:
            existing = self.session(doc["id"])
            if existing != doc:
                raise AppError(
                    "IDEMPOTENCY_CONFLICT",
                    "A sessão trimestral já existe com outros parâmetros.",
                    status=409,
                )
            return existing
        try:
            self.dataset(data["dataset_id"])
            if data.get("visual_dataset_id"):
                self.dataset(data["visual_dataset_id"])
        except AppError:
            # Dataset deletion may race with insertion after the initial check.
            if self.db.sessions.find_one({"id": doc["id"]}):
                self.delete_session(doc["id"])
            raise
        return doc

    def run(self, run_id):
        doc = self.db.runs.find_one({"id": run_id})
        if not doc or doc["status"] == "deleting":
            raise AppError("NOT_FOUND", "Processamento não encontrado.", status=404)
        return clean(doc)

    def delete_run(self, run_id):
        run = self.run(run_id)
        if run["status"] not in ("completed", "failed", "cancelled"):
            raise AppError(
                "RUN_ACTIVE", "Aguarde o término do processamento para excluir.", status=409
            )
        # Remove results first so an interrupted deletion can safely be retried.
        self.db.series.delete_many({"run_id": run_id})
        self.db.runs.delete_one(
            {"id": run_id, "status": {"$in": ["completed", "failed", "cancelled"]}}
        )

    def cancel_run(self, run_id):
        doc = self.db.runs.find_one_and_update(
            {"id": run_id, "status": {"$in": ["queued", "running"]}},
            {"$set": {"status": "cancelled", "cancelled_at": now().isoformat()}},
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            doc = self.run(run_id)
            if doc["status"] != "cancelled":
                raise AppError("RUN_NOT_CANCELLABLE", "O processamento já terminou.", status=409)
        self.db.series.delete_many({"run_id": run_id})
        return clean(doc)

    def ensure_active(self, job):
        if self.db.runs.find_one(self.ownership(job), {"_id": 1}):
            return
        state = self.db.runs.find_one({"id": job["id"]}, {"status": 1})
        if state and state["status"] == "cancelled":
            raise AppError("RUN_CANCELLED", "Processamento cancelado pelo usuário.", status=409)
        raise AppError("LEASE_LOST", "Posse da tarefa expirada ou perdida.", status=409)

    def update_metrics(self, job, metrics, processed_candles):
        self.db.runs.update_one(
            {"id": job["id"], "attempt_id": job["attempt_id"]},
            {"$set": {"metrics": metrics, "processed_candles": processed_candles}},
        )

    def update_progress(self, job, count):
        self.db.runs.update_one(self.ownership(job), {"$set": {"processed_candles": count}})

    def worker_queue_stats(self):
        current = now()
        durations = (
            "queue_wait_seconds",
            "read_seconds",
            "compute_seconds",
            "write_seconds",
            "total_seconds",
        )
        groups = list(
            self.db.runs.aggregate(
                [
                    {
                        "$group": {
                            "_id": "$status",
                            "count": {"$sum": 1},
                            "oldest": {"$min": "$created_at"},
                            **{field: {"$avg": f"$metrics.{field}"} for field in durations},
                        }
                    }
                ]
            )
        )
        counts = dict.fromkeys(("queued", "running", "completed", "failed", "cancelled"), 0)
        oldest = 0.0
        averages = dict.fromkeys(durations)
        for group in groups:
            if group["_id"] in counts:
                counts[group["_id"]] = group["count"]
            if group["_id"] == "queued" and group.get("oldest"):
                oldest = max(0, (current - datetime.fromisoformat(group["oldest"])).total_seconds())
            if group["_id"] == "completed":
                averages = {field: group.get(field) for field in durations}
        active = {"status": "running", "lease_until": {"$gt": current}, "worker_id": {"$ne": None}}
        return {
            "counts": counts,
            "expired_leases": self.db.runs.count_documents(
                {"status": "running", "lease_until": {"$lte": current}}
            ),
            "active_workers": len(self.db.runs.distinct("worker_id", active)),
            "oldest_queued_seconds": oldest,
            "average_completed_metrics": averages,
        }

    def create_run(
        self,
        session_id,
        strategy_id,
        parameters,
        key,
        policy,
        auxiliary_filename=None,
        combination_snapshot=None,
        series_metadata=None,
        kind="backtest",
        indicator_normalization=None,
    ):
        session = self.session(session_id)
        dataset = self.dataset(session["dataset_id"])
        if session.get("visual_dataset_id"):
            self.dataset(session["visual_dataset_id"])
        request_data = {"strategy_id": strategy_id, "parameters": parameters}
        if policy.get("secondary_signals"):
            source = self.dataset(policy["secondary_dataset_id"])
            SecondarySnapshot.from_policy(policy).validate_source(source)
            request_data["secondary_signals"] = policy["secondary_signals"]
            request_data["secondary_content_hash"] = policy["secondary_content_hash"]
            # Preserve @1 hashes; a new clock must not reuse a legacy idempotency key.
            if policy["secondary_contract"] != "SECONDARY_SIGNALS@1":
                request_data["secondary_contract"] = policy["secondary_contract"]
        if policy.get("forced_end_policy"):
            request_data["forced_end_policy"] = policy["forced_end_policy"]
        if policy.get("execution_profile"):
            request_data["execution_profile"] = policy["execution_profile"]
            if policy.get("intrabar_content_hash"):
                request_data["intrabar_content_hash"] = policy["intrabar_content_hash"]
        if auxiliary_filename is not None:
            request_data["auxiliary_filename"] = auxiliary_filename
        if combination_snapshot is not None:
            request_data["combination_snapshot"] = combination_snapshot
        request_hash = digest(request_data)
        if key is not None:
            existing = self.db.runs.find_one({"session_id": session_id, "idempotency_key": key})
            if existing:
                return self._idempotent(existing, request_hash)
        doc = {
            "id": uuid4().hex,
            "session_id": session_id,
            "kind": kind,
            "strategy_id": strategy_id,
            "parameters": parameters,
            "auxiliary_filename": auxiliary_filename,
            "combination_snapshot": combination_snapshot,
            "series_metadata": series_metadata or {},
            "status": "queued",
            "summary": None,
            "error": None,
            "request_hash": request_hash,
            "session_snapshot": session,
            "dataset_snapshot": {
                k: dataset[k] for k in ("id", "content_hash", "symbol", "interval")
            },
            "policy": policy,
            "created_at": now().isoformat(),
        }
        if indicator_normalization is not None:
            doc["indicator_normalization"] = indicator_normalization
        if key is not None:
            doc["idempotency_key"] = key
        try:
            self.db.runs.insert_one(doc.copy())
        except DuplicateKeyError:
            return self._idempotent(
                self.db.runs.find_one({"session_id": session_id, "idempotency_key": key}),
                request_hash,
            )
        try:
            self.session(session_id)
            self.dataset(session["dataset_id"])
            if session.get("visual_dataset_id"):
                self.dataset(session["visual_dataset_id"])
            if policy.get("analysis_sources"):
                for sources in json.loads(policy["analysis_sources"]).values():
                    for source in sources.values():
                        self.dataset(source["id"])
            if policy.get("secondary_dataset_id"):
                source = self.dataset(policy["secondary_dataset_id"])
                SecondarySnapshot.from_policy(policy).validate_source(source)
            linked = policy.get("intrabar_dataset_snapshot")
            if linked:
                source = self.dataset(linked["id"])
                if source["content_hash"] != linked["content_hash"]:
                    raise AppError("SOURCE_CHANGED", "Fonte intrabar alterada.", status=409)
        except AppError:
            # Session deletion may race with insertion after the initial check.
            self.db.runs.delete_one({"id": doc["id"]})
            self.db.series.delete_many({"run_id": doc["id"]})
            raise
        return doc

    @staticmethod
    def _idempotent(existing, request_hash):
        if existing["request_hash"] != request_hash:
            # Old completed runs retain their original hashes and snapshots.
            # Accept an equivalent canonical request without rewriting history.
            if (
                existing.get("kind") == "analysis"
                and existing.get("strategy_id") == "INDICATOR_ANALYSIS@1"
            ):
                from candlelab.domain.indicator_normalization import normalize_parameters

                original = {
                    "strategy_id": existing["strategy_id"],
                    "parameters": existing["parameters"],
                }
                if digest(original) == existing["request_hash"]:
                    try:
                        parameters, _ = normalize_parameters(existing["parameters"])
                        canonical = dict(original, parameters=parameters)
                        if digest(canonical) == request_hash:
                            return clean(existing)
                    except (ValueError, KeyError, TypeError, AppError):
                        pass
            raise AppError(
                "IDEMPOTENCY_CONFLICT",
                "Chave de idempotência usada com outros parâmetros.",
                status=409,
            )
        return clean(existing)

    def claim(self):
        current = now()
        doc = self.db.runs.find_one_and_update(
            {
                "$or": [
                    {"status": "queued"},
                    {"status": "running", "lease_until": {"$lte": current}},
                ]
            },
            {
                "$set": {
                    "status": "running",
                    "attempt_id": uuid4().hex,
                    "lease_until": current + timedelta(seconds=self.settings.lease_seconds),
                    "started_at": current.isoformat(),
                    "worker_id": f"{socket.gethostname()}:{os.getpid()}",
                    "processed_candles": 0,
                },
                "$inc": {"attempts": 1},
                "$unset": {"metrics": ""},
            },
            sort=[("created_at", ASCENDING), ("id", ASCENDING)],
            return_document=ReturnDocument.AFTER,
        )
        if doc and not doc.get("first_started_at"):
            self.db.runs.update_one(
                {"id": doc["id"], "attempt_id": doc["attempt_id"], "first_started_at": None},
                {"$set": {"first_started_at": current.isoformat()}},
            )
            doc["first_started_at"] = current.isoformat()
        return doc

    def ownership(self, job):
        return {
            "id": job["id"],
            "status": "running",
            "attempt_id": job["attempt_id"],
            "lease_until": {"$gt": now()},
        }

    def renew(self, job):
        result = self.db.runs.update_one(
            self.ownership(job),
            {"$set": {"lease_until": now() + timedelta(seconds=self.settings.lease_seconds)}},
        )
        if not result.matched_count:
            self.ensure_active(job)
            raise AppError("LEASE_LOST", "Posse da tarefa expirada.", status=409)

    def save_results(self, job, result):
        for kind in ("indicators", "events", "equity", "ledger", "evaluations") + (
            ("equity_secondary",) if "equity_secondary" in result else ()
        ):
            rows = result[kind]
            for offset in range(0, len(rows), self.settings.batch_size):
                self.renew(job)
                self.db.series.insert_many(
                    [
                        {
                            "run_id": job["id"],
                            "attempt_id": job["attempt_id"],
                            "kind": kind,
                            "open_time_ms": row.get("open_time_ms", -1),
                            "seq": index,
                            "point": row,
                        }
                        for index, row in enumerate(
                            rows[offset : offset + self.settings.batch_size], start=offset
                        )
                    ]
                )
                try:
                    self.renew(job)
                except AppError:
                    self.db.series.delete_many(
                        {"run_id": job["id"], "attempt_id": job["attempt_id"]}
                    )
                    return False
        updated = self.db.runs.update_one(
            self.ownership(job),
            {
                "$set": {
                    "status": "completed",
                    "error": None,
                    "summary": result["summary"],
                    "diagnostics": result["diagnostics"],
                    "published_attempt_id": job["attempt_id"],
                    "completed_at": now().isoformat(),
                }
            },
        )
        if not updated.matched_count:
            self.db.series.delete_many({"run_id": job["id"], "attempt_id": job["attempt_id"]})
        return bool(updated.matched_count)

    def fail(self, job, error):
        return self.db.runs.update_one(
            self.ownership(job), {"$set": {"status": "failed", "error": error}}
        ).matched_count

    def page(self, collection, query, limit, cursor=None, time_range=None, projection=None):
        scope = digest({"collection": collection, "query": query, "range": time_range})
        if cursor:
            import base64

            try:
                decoded = json.loads(base64.urlsafe_b64decode(cursor.encode()))
                if decoded["scope"] != scope or not isinstance(decoded["last"], str):
                    raise ValueError()
                after = decoded["last"]
                if collection in ("candles", "series"):
                    stamp, seq = map(int, after.split(":"))
                    if not 0 <= stamp <= MAX_TIME_MS or not 0 <= seq <= 2**63 - 1:
                        raise ValueError()
                    if collection == "candles":
                        query = {"$and": [query, {"open_time_ms": {"$gt": stamp}}]}
                    else:
                        query = {
                            "$and": [
                                query,
                                {
                                    "$or": [
                                        {"open_time_ms": {"$gt": stamp}},
                                        {"open_time_ms": stamp, "seq": {"$gt": seq}},
                                    ]
                                },
                            ]
                        }
                else:
                    if not after or len(after) > 128:
                        raise ValueError()
                    query = {"$and": [query, {"id": {"$gt": after}}]}
            except (ValueError, KeyError, TypeError, UnicodeError):
                raise invalid("cursor", "Cursor inválido para esta consulta.") from None
        if time_range:
            lower, upper = time_range
            times = {}
            if lower is not None:
                times["$gte"] = lower
            if upper is not None:
                times["$lt"] = upper
            if times:
                query = {"$and": [query, {"open_time_ms": times}]}
        order = (
            [("open_time_ms", 1), ("seq", 1)]
            if collection in ("candles", "series")
            else [("id", 1)]
        )
        docs = list(self.db[collection].find(query, projection).sort(order).limit(limit + 1))
        next_cursor = None
        if len(docs) > limit:
            import base64

            last = docs[limit - 1]
            after = (
                f"{last['open_time_ms']}:{last.get('seq', 0)}"
                if collection in ("candles", "series")
                else last["id"]
            )
            next_cursor = base64.urlsafe_b64encode(
                json.dumps({"scope": scope, "last": after}).encode()
            ).decode()
        items = [d["point"] if collection == "series" else clean(d) for d in docs[:limit]]
        return {"items": items, "next_cursor": next_cursor}
