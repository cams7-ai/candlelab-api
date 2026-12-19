import json

from candlelab.domain.errors import AppError
from candlelab.infrastructure.store import clean, digest, now
from pymongo.errors import DuplicateKeyError


def publish(store, request, provenance=None):
    rows = json.loads(request.snapshot_json)
    key = "observed_at_ms" if request.indicator_id == "OPEN_INTEREST@1" else "published_at_ms"
    if request.indicator_id in (
        "SCALPING@1",
        "ARBITRAGE@1",
        "MARKET_MAKING@1",
        "PAIRS_TRADING@1",
        "MACHINE_LEARNING@1",
        "MOMENTUM_RANKING@2",
    ):
        key = "open_time_ms"
    # Canonical JSON handles whitespace/key order and duplicate concurrent imports.
    snapshot = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    identity = {
        "indicator_id": request.indicator_id,
        "symbol": request.symbol,
        "currency": request.currency,
        "source": request.source,
        "content_hash": digest(rows),
    }
    source_id = digest(identity)
    document = {
        "_id": source_id,
        "id": source_id,
        **identity,
        "name": request.name,
        "snapshot_json": snapshot,
        "observation_count": len(rows),
        "first_observed_at_ms": rows[0][key] if rows else None,
        "last_observed_at_ms": rows[-1][key] if rows else None,
        "created_at": now().isoformat(),
        "provenance": provenance or {"mode": "UPLOAD"},
        "synthetic": request.source.startswith(
            (
                "MOCK_PRICE_TARGET@1",
                "MOCK_OPEN_INTEREST@1",
                "MOCK_SCALPING@1",
                "MOCK_ARBITRAGE@1",
                "MOCK_MARKET_MAKING@1",
                "MOCK_PAIRS_TRADING@1",
                "MOCK_MACHINE_LEARNING@1",
                "MOCK_MOMENTUM_RANKING@2",
            )
        ),
    }
    try:
        store.db.external_sources.update_one(
            {"_id": source_id}, {"$setOnInsert": document}, upsert=True
        )
    except DuplicateKeyError:
        pass
    return get_source(store, source_id)


def get_source(store, source_id):
    document = store.db.external_sources.find_one({"id": source_id})
    if document is None:
        raise AppError("NOT_FOUND", "Fonte externa não encontrada.", status=404)
    return clean(document)
