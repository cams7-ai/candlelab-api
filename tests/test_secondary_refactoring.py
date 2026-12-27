from dataclasses import replace

import pytest

from conftest import upload
from test_visual_candles import auxiliary_rows
from test_secondary_signals import series
from candlelab.domain.errors import AppError
from candlelab.domain.execution_profile import validate_intrabar
from candlelab.domain.secondary_signals import SecondarySignals, validate_secondary_prices
from candlelab.domain.secondary_snapshot import SecondarySnapshot


def test_secondary_snapshot_round_trip_and_validation():
    config = SecondarySignals(dataset_id="lower", interval="5m")
    source = {"id": "lower", "interval": "5m", "content_hash": "abc"}
    snapshot = SecondarySnapshot.capture(source, config)
    policy = snapshot.policy_fields()
    assert SecondarySnapshot.from_policy(policy) == snapshot
    snapshot.validate_source(source)
    for key, value in [("id", "other"), ("interval", "1m"), ("content_hash", "changed")]:
        with pytest.raises(AppError):
            snapshot.validate_source(dict(source, **{key: value}))
    for key, value in [
        ("secondary_contract", "unknown"),
        ("secondary_interval", "1m"),
        ("secondary_dataset_id", "other"),
        ("secondary_signals", "{}"),
        ("secondary_content_hash", None),
    ]:
        with pytest.raises(AppError):
            SecondarySnapshot.from_policy(dict(policy, **{key: value}))
    with pytest.raises(AppError):
        SecondarySnapshot.from_policy({})


def test_catalog_links_are_batched_and_cross_page(client, store, rows):
    main = upload(client, rows).json()
    lower = upload(client, auxiliary_rows(rows), "1m").json()
    store.link_visual_source(main["id"], lower["id"], reused=True)
    # Plain catalog preserves the previous response shape, including null cursor.
    plain = client.get("/api/v1/datasets").json()
    assert plain["next_cursor"] is None
    assert all("secondary_source_ids" not in item for item in plain["items"])
    by_id = {}
    cursor = None
    for _ in range(2):
        response = client.get(
            "/api/v1/datasets",
            params={"limit": 1, "include_links": "true", **({"cursor": cursor} if cursor else {})},
        )
        assert response.status_code == 200
        page = response.json()
        by_id.update((item["id"], item) for item in page["items"])
        cursor = page["next_cursor"]
    assert cursor is None
    assert by_id[main["id"]]["secondary_source_ids"] == [lower["id"]]
    assert by_id[main["id"]]["is_secondary"] is False
    assert by_id[lower["id"]]["is_secondary"] is True
    store.delete_visual_source(main["id"], lower["id"])
    page = client.get("/api/v1/datasets?include_links=true").json()
    assert all(
        not item["is_secondary"] and not item["secondary_source_ids"] for item in page["items"]
    )


def test_catalog_ignores_dangling_or_unpublished_links(client, store, rows):
    main = upload(client, rows).json()
    store.db.visual_sources.insert_one({"main_id": main["id"], "auxiliary_id": "missing"})
    store.db.visual_sources.insert_one({"main_id": "missing", "auxiliary_id": main["id"]})
    item = client.get("/api/v1/datasets?include_links=true").json()["items"][0]
    assert item["secondary_source_ids"] == []
    assert not item["is_secondary"]


def test_shared_ohlc_checks_preserve_each_coverage_policy():
    main, lower = series()
    assert validate_secondary_prices(main, lower, 3600000, 300000) == lower
    with pytest.raises(AppError):
        validate_secondary_prices(main, lower[:-1], 3600000, 300000)
    with pytest.raises(AppError):
        validate_secondary_prices(
            main, [replace(lower[0], high=lower[0].high + 10000), *lower[1:]], 3600000, 300000
        )
    # Intrabar validation retains its strict one-minute contract and error field.
    with pytest.raises(AppError):
        validate_intrabar(main, lower)


def test_catalog_reads_links_once_for_a_full_page(client, store, rows, monkeypatch):
    main = upload(client, rows).json()
    lower = upload(client, auxiliary_rows(rows), "1m").json()
    store.link_visual_source(main["id"], lower["id"], reused=True)
    original = store.db.visual_sources.find
    calls = []

    def find(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(store.db.visual_sources, "find", find)
    page = store.dataset_page(50, include_links=True)
    assert len(page["items"]) == 2
    assert len(calls) == 1
