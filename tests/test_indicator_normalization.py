"""Reversible canonical writes, historical projections and idempotency safety."""

import copy
import json

import pytest

from candlelab.application.indicator_migration import migrate, rollback
from candlelab.domain.analysis import (
    ANALYSIS_ID,
    AnalysisRequest,
    analysis_metadata,
    simulate_analysis,
)
from candlelab.domain.indicator_normalization import (
    normalize_request,
    project_request,
    restore_request,
)
from candlelab.domain.run_policies import analysis_policy
from candlelab.worker import Worker
from conftest import upload, session
from test_indicator_reuse import datasets


LEGACY_IDS = [
    "RETURN_CORRELATION@1",
    "MA_RIBBON@1",
    "ANCHORED_VWAP@1",
    "ANCHORED_VWAP@2",
    "VWAP@1",
    "VWAP_PERIODIC@1",
    "PIVOTS_STANDARD@1",
    "DAILY_TWAP@1",
    "EMA@1",
    "EMA@2",
    "MACD@1",
    "MACD@2",
    "DONCHIAN@1",
    "DONCHIAN@2",
    "TECHNICAL_RATINGS_MA@1",
    "TECHNICAL_RATINGS@2",
]


def body(identifier="EMA@2", parameters=None):
    return {"indicators": [dict(key="node", indicator_id=identifier, parameters=parameters or {})]}


@pytest.fixture(scope="module")
def data():
    return datasets()["boundaries"]


@pytest.mark.parametrize("identifier", LEGACY_IDS)
def test_reversible_modes_and_exact_series(identifier, data):
    parameters = {}
    if identifier == "RETURN_CORRELATION@1":
        parameters["comparison_json"] = json.dumps(
            [
                dict(open_time_ms=c.open_time_ms, close_time_ms=c.close_time_ms, close=str(c.close))
                for c in data
            ]
        )
    original = AnalysisRequest.model_validate(body(identifier, parameters))
    canonical, record = normalize_request(original)
    assert record and record["original_selection_patches"][0]["indicator_id"] == identifier
    assert restore_request(canonical, record).model_dump_json() == original.model_dump_json()
    assert project_request(original, record).model_dump_json() == canonical.model_dump_json()
    original_result = simulate_analysis(data, original.model_dump())
    canonical_result = simulate_analysis(data, canonical.model_dump())
    assert original_result["indicators"] == canonical_result["indicators"]
    assert normalize_request(canonical) == (canonical, None)


def test_large_snapshots_are_not_duplicated_in_provenance(data):
    snapshot = json.dumps(
        [
            dict(open_time_ms=c.open_time_ms, close_time_ms=c.close_time_ms, close=str(c.close))
            for c in data
        ]
    )
    original = AnalysisRequest.model_validate(
        body("RETURN_CORRELATION@1", dict(comparison_json=snapshot))
    )
    canonical, record = normalize_request(original)
    assert len(json.dumps(record)) < 2000
    assert restore_request(canonical, record) == original
    tampered = canonical.model_copy(deep=True)
    tampered.indicators[0].parameters["period"] = 2
    with pytest.raises(ValueError):
        restore_request(tampered, record)


def make_session(client, rows):
    dataset = upload(client, rows).json()
    return session(client, dataset["id"]).json()


def old_run(client, store, settings, rows, identifier="EMA@2", key="old"):
    sess = make_session(client, rows)
    request = AnalysisRequest.model_validate(body(identifier))
    policy = analysis_policy(request, settings.instrument("BTCUSDT", "5m"), {})
    run = store.create_run(
        sess["id"],
        ANALYSIS_ID,
        {"indicators_json": request.model_dump_json()},
        key,
        policy,
        series_metadata=analysis_metadata(request),
        kind="analysis",
    )
    assert Worker(store).once()
    return store.db.runs.find_one({"id": run["id"]}), request


def test_new_legacy_requests_store_canonical_ids_and_keep_idempotency(client, store, rows):
    sess = make_session(client, rows)
    path = f"/api/v1/sessions/{sess['id']}/analyses"
    original = AnalysisRequest.model_validate(body("MACD@1"))
    canonical, _ = normalize_request(original)
    headers = {"Idempotency-Key": "normalized"}
    created = client.post(path, json=original.model_dump(), headers=headers)
    assert created.status_code == 202, created.text
    run = created.json()
    saved = store.db.runs.find_one({"id": run["id"]})
    assert saved["parameters"]["indicators_json"] == canonical.model_dump_json()
    assert saved["indicator_normalization"]["scope"] == "canonical_write"
    assert restore_request(canonical, saved["indicator_normalization"]) == original
    assert client.post(path, json=original.model_dump(), headers=headers).json()["id"] == run["id"]
    assert client.post(path, json=canonical.model_dump(), headers=headers).json()["id"] == run["id"]
    assert client.post(path, json=body("MACD@3"), headers=headers).status_code == 409
    assert Worker(store).once()
    assert store.db.runs.find_one({"id": run["id"]})["status"] == "completed"


def test_existing_hash_and_snapshot_survive_alias_retries(client, store, settings, rows):
    saved, original = old_run(client, store, settings, rows)
    canonical, _ = normalize_request(original)
    path = f"/api/v1/sessions/{saved['session_id']}/analyses"
    headers = {"Idempotency-Key": "old"}
    for request in (original, canonical):
        response = client.post(path, json=request.model_dump(), headers=headers)
        assert response.status_code == 202, response.text
        assert response.json()["id"] == saved["id"]
    assert client.post(path, json=body("EMA@2", dict(period=3)), headers=headers).status_code == 409
    assert store.db.runs.find_one({"id": saved["id"]}) == saved


def test_verified_migration_is_additive_repeatable_and_reversible(client, store, settings, rows):
    original, request = old_run(client, store, settings, rows, "MACD@1")
    series = list(store.db.series.find({"run_id": original["id"]}))
    assert migrate(store)["counts"] == {"verified": 1}
    assert store.db.runs.find_one({"id": original["id"]}) == original
    assert migrate(store, apply=True)["counts"] == {"migrated": 1}
    updated = store.db.runs.find_one({"id": original["id"]})
    projection = updated.pop("indicator_normalization")
    assert updated == original
    assert list(store.db.series.find({"run_id": original["id"]})) == series
    assert projection["verification"]["candles"] == len(rows)
    assert project_request(request, projection) == normalize_request(request)[0]
    assert migrate(store, apply=True)["counts"] == {"already_normalized": 1}
    assert rollback(store) == 1
    assert store.db.runs.find_one({"id": original["id"]}) == original


def test_migration_rejects_mismatched_published_values(client, store, settings, rows):
    original, _ = old_run(client, store, settings, rows)
    store.db.series.update_one(
        {"run_id": original["id"], "kind": "indicators", "seq": 0},
        {"$set": {"point.values.node__value": "999"}},
    )
    assert migrate(store, apply=True)["counts"] == {"blocked": 1}
    assert store.db.runs.find_one({"id": original["id"]}) == original


def test_migration_checks_state_again_before_writing(client, store, settings, rows, monkeypatch):
    import candlelab.application.indicator_migration as migration

    original, _ = old_run(client, store, settings, rows)
    verify = migration.verified_projection

    def race(store, run):
        result = verify(store, run)
        store.db.runs.update_one({"id": run["id"]}, {"$set": {"status": "running"}})
        return result

    monkeypatch.setattr(migration, "verified_projection", race)
    assert migrate(store, apply=True)["counts"] == {"concurrent_change": 1}
    updated = copy.deepcopy(original)
    updated["status"] = "running"
    assert store.db.runs.find_one({"id": original["id"]}) == updated
    assert migrate(store, apply=True)["counts"] == {"skipped_active_or_unfinished": 1}


def test_existing_provenance_is_checked_before_skipping(client, store, settings, rows):
    original, _ = old_run(client, store, settings, rows)
    assert migrate(store, apply=True)["counts"] == {"migrated": 1}
    store.db.runs.update_one(
        {"id": original["id"]},
        {"$set": {"indicator_normalization.canonical_parameters_sha256": "invalid"}},
    )
    assert migrate(store, apply=True)["counts"] == {"blocked": 1}
