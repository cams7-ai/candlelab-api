"""Mesmo adaptador com MongoDB e Redis reais; sem nenhuma chamada à Binance."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from redis import Redis

from candlelab.api import create_app
from candlelab.application.service import Service
from candlelab.config import Settings
from candlelab.domain.indicator_normalization import normalize_request, restore_request
from candlelab.infrastructure.binance import BinanceClient
from candlelab.infrastructure.store import MongoStore, now
from candlelab.worker import Worker
from conftest import session

pytestmark = pytest.mark.integration


@pytest.fixture
def real_store():
    uri = os.getenv("CANDLELAB_TEST_MONGO_URI")
    if not uri:
        pytest.skip("CANDLELAB_TEST_MONGO_URI não configurada.")
    settings = Settings(
        _env_file=None,
        mongo_uri=uri,
        mongo_database="candlelab_test_" + uuid4().hex,
        redis_url=os.getenv("CANDLELAB_TEST_REDIS_URL", "redis://localhost:6379/0"),
    )
    store = MongoStore(settings)
    store.indexes()
    try:
        yield store
    finally:
        cleanup = MongoStore(settings)
        cleanup.client.drop_database(settings.mongo_database)
        cleanup.client.close()
        store.client.close()


def test_mongodb_concurrency_reconnect_and_worker(real_store, rows):
    settings = real_store.settings
    service = Service(settings, real_store, None)
    with ThreadPoolExecutor(max_workers=8) as pool:
        datasets = list(
            pool.map(
                lambda _: service.upload(
                    json.dumps(rows).encode(), "fixture.json", "BTCUSDT", "5m"
                ),
                range(16),
            )
        )
    assert len({d["id"] for d in datasets}) == 1
    assert real_store.db.candles.count_documents({}) == len(rows)
    # Close the client and construct a new adapter, as separate API/worker processes do.
    real_store.client.close()
    reopened = MongoStore(settings)
    try:
        assert reopened.dataset(datasets[0]["id"])["candle_count"] == len(rows)
        app = create_app(
            settings,
            reopened,
            BinanceClient(
                settings, httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
            ),
        )
        with TestClient(app) as client:
            sess = session(client, datasets[0]["id"]).json()
            path = f"/api/v1/sessions/{sess['id']}/runs"
            request = {
                "strategy_id": "SMA_CROSS@1",
                "parameters": {"short_window": 2, "long_window": 3},
            }
            with ThreadPoolExecutor(max_workers=8) as pool:
                runs = list(
                    pool.map(
                        lambda _: client.post(
                            path, json=request, headers={"Idempotency-Key": "same"}
                        ).json(),
                        range(16),
                    )
                )
            assert len({r["id"] for r in runs}) == 1
            stale = reopened.claim()
            reopened.db.runs.update_one(
                {"id": stale["id"]}, {"$set": {"lease_until": now() - timedelta(seconds=1)}}
            )
            assert Worker(reopened).once()
            run = client.get("/api/v1/runs/" + runs[0]["id"]).json()
            assert run["status"] == "completed", run
            assert (
                reopened.fail(
                    stale, {"error": {"code": "STALE", "message": "stale", "details": []}}
                )
                == 0
            )
            points = client.get(f"/api/v1/runs/{run['id']}/series?kind=equity").json()["items"]
            assert len(points) == len(rows)
    finally:
        reopened.client.close()


def test_redis_cache_and_mongodb_fallback(real_store, rows):
    settings = real_store.settings
    redis = Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=1)
    redis.ping()
    from candlelab.infrastructure.cache import CandleCache

    cache = CandleCache(settings, redis)
    key = "candlelab:integration:" + uuid4().hex
    calls = []
    try:

        def loader():
            calls.append(1)
            return {"items": [], "next_cursor": None}

        assert cache.read(key, loader) == cache.read(key, loader)
        assert calls == [1]
        assert 0 < redis.ttl(key) <= settings.cache_ttl
        redis.set(key, "invalid-json")
        assert cache.read(key, loader)["items"] == []
        assert calls == [1, 1]
    finally:
        redis.delete(key)
        redis.close()


def test_all_tutorial_runs_persist_with_real_mongodb(real_store):
    import math
    from candlelab.domain.strategies import catalog
    from candlelab.schemas import RunRequest
    from test_tutorial import candles, auxiliary

    service = Service(real_store.settings, real_store, None)
    data = candles([round(100 + 8 * math.sin(i / 5) + i / 20, 4) for i in range(120)])
    raw = [
        [
            c.open_time_ms,
            str(c.open),
            str(c.high),
            str(c.low),
            str(c.close),
            str(c.base_volume),
            c.close_time_ms,
            "100",
            1,
            "1",
            "1",
            "0",
        ]
        for c in data
    ]
    dataset = service.upload(json.dumps(raw).encode(), "synthetic.json", "BTCUSDT", "1m")
    sess = real_store.create_session(
        dict(
            name="All tutorial strategies",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    for item in catalog()[4:]:
        parameters = (
            {"auxiliary_json": json.dumps(auxiliary(data))} if item["required_data"] else {}
        )
        run = service.run(
            sess["id"],
            RunRequest(
                strategy_id=item["id"],
                parameters=parameters,
                execution={} if item["id"] == "ORDER_COMBINATION@1" else None,
            ),
            None,
        )
        assert Worker(real_store).once()
        result = real_store.run(run["id"])
        assert result["status"] == "completed", (item["id"], result.get("error"))
        assert result["parameters"] == run["parameters"]
        assert real_store.db.series.count_documents({"run_id": run["id"], "kind": "equity"}) == len(
            data
        )


def test_independent_analysis_persists_without_financial_series(real_store, rows):
    from candlelab.domain.analysis import AnalysisRequest

    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(json.dumps(rows).encode(), "fixture.json", "BTCUSDT", "5m")
    sess = real_store.create_session(
        dict(
            name="Indicator analysis",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    request = AnalysisRequest(
        indicators=[
            dict(key="short", indicator_id="SMA@1", parameters={"period": 2}),
            dict(key="long", indicator_id="MACD@2", parameters={}, outputs=["histogram"]),
            dict(key="alligator", indicator_id="WILLIAMS_ALLIGATOR@1", outputs=["lips"]),
            dict(key="twap", indicator_id="DAILY_TWAP@1"),
            dict(key="kama", indicator_id="KAMA@1", parameters={"period": 2}),
            dict(
                key="stoch",
                indicator_id="STOCH_RSI@1",
                parameters={"rsi_period": 2, "stoch_period": 2, "k_period": 1, "d_period": 1},
            ),
            dict(
                key="connors",
                indicator_id="CONNORS_RSI@1",
                parameters={"price_period": 2, "streak_period": 2, "rank_period": 3},
            ),
            dict(key="hv", indicator_id="HISTORICAL_VOLATILITY@1", parameters={"period": 3}),
        ]
    )
    run = service.analyze(sess["id"], request, "independent-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert final["kind"] == "analysis" and final["status"] == "completed"
        assert final["summary"] is None
        canonical, _ = normalize_request(request)
        assert final["parameters"] == {"indicators_json": canonical.model_dump_json()}
        assert restore_request(canonical, final["indicator_normalization"]) == request
        assert final["series_metadata"] == run["series_metadata"]
        assert set(final["series_metadata"]) == {
            "short__value",
            "long__histogram",
            "alligator__lips",
            "twap__value",
            "kama__value",
            "stoch__k",
            "stoch__d",
            "connors__value",
            "hv__value",
        }
        assert reopened.db.series.count_documents(
            {"run_id": run["id"], "kind": "indicators"}
        ) == len(rows)
        assert (
            reopened.db.series.count_documents(
                {"run_id": run["id"], "kind": {"$in": ["events", "equity", "ledger"]}}
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_context_analysis_reopens_real_persisted_values(real_store, rows):
    from candlelab.domain.analysis import AnalysisRequest

    data = []
    for i in range(610):
        row = list(rows[i % len(rows)])
        row[0], row[6] = i * 300000, (i + 1) * 300000 - 1
        data.append(row)
    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(json.dumps(data).encode(), "context.json", "BTCUSDT", "5m")
    sess = real_store.create_session(
        dict(
            name="Context indicators",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    request = AnalysisRequest(
        indicators=[
            dict(key="cross", indicator_id="MA_CROSS@1", outputs=["crossing"]),
            dict(key="ribbon", indicator_id="MA_RIBBON@1", outputs=["short"]),
            dict(key="ols", indicator_id="ROLLING_REGRESSION_CHANNEL@1", outputs=["mean"]),
            dict(
                key="fractal", indicator_id="WILLIAMS_FRACTAL@1", outputs=["high", "pivot_time_ms"]
            ),
            dict(
                key="relative",
                indicator_id="RELATIVE_VOLUME_TIME@1",
                parameters=dict(days=2, mode="cumulative"),
            ),
            dict(key="session", indicator_id="UTC_SESSIONS@1", outputs=["active_a"]),
        ]
    )
    run = service.analyze(sess["id"], request, "context-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert (
            final["status"] == "completed"
            and final["kind"] == "analysis"
            and final["summary"] is None
        )
        canonical, _ = normalize_request(request)
        assert final["parameters"] == dict(indicators_json=canonical.model_dump_json())
        assert restore_request(canonical, final["indicator_normalization"]) == request
        points = [
            doc["point"]
            for doc in reopened.db.series.find(dict(run_id=run["id"], kind="indicators")).sort(
                "open_time_ms", 1
            )
        ]
        assert len(points) == 610
        assert all(set(p["values"]) == set(final["series_metadata"]) for p in points)
        assert points[287]["values"]["relative__value"] is None
        assert points[288]["values"]["relative__value"] == "1"
        assert points[84]["values"]["session__active_a"] == "1"
        assert points[180]["values"]["session__active_a"] == "0"
        assert points[118]["values"]["ols__mean"] is None
        assert points[119]["values"]["ols__mean"] is not None
        assert (
            reopened.db.series.count_documents(
                dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_confirmation_analysis_persists_annex_events_without_financial_series(real_store):
    from pathlib import Path
    import math
    from candlelab.domain.analysis import AnalysisRequest

    reference = json.loads(
        (Path(__file__).parent / "fixtures/report_confirmation_reference.json").read_text()
    )
    selected = {
        "RSI_DIVERGENCE@1": ["bullish", "bearish", "pivot_time_ms"],
        "KNOXVILLE_DIVERGENCE@1": ["bullish", "bearish", "pivot_time_ms"],
        "ROB_BOOKER_REVERSAL@1": ["condition"],
        "UTC_BLOCK_PIVOT@1": ["value"],
        "MISSED_PIVOT@1": ["missed_pivot"],
    }
    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(
        json.dumps(reference["candles"]).encode(), "confirmations.json", "BTCUSDT", "1h"
    )
    sess = real_store.create_session(
        dict(
            name="Confirmed indicators",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    request = AnalysisRequest(
        indicators=[
            dict(key="node" + str(i), indicator_id=case["id"], outputs=selected[case["id"]])
            for i, case in enumerate(reference["cases"])
        ]
    )
    run = service.analyze(sess["id"], request, "confirmed-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert final["status"] == "completed" and final["summary"] is None
        assert final["parameters"] == dict(indicators_json=request.model_dump_json())
        points = [
            d["point"]
            for d in reopened.db.series.find(dict(run_id=run["id"], kind="indicators")).sort(
                "open_time_ms", 1
            )
        ]
        assert len(points) == 1200 and all(
            set(p["values"]) == set(final["series_metadata"]) for p in points
        )
        for index, case in enumerate(reference["cases"]):
            for field in selected[case["id"]]:
                for point, expected in zip(points, case["series"][field]):
                    value = point["values"][f"node{index}__{field}"]
                    if expected is None:
                        assert value is None
                    else:
                        assert value is not None and math.isclose(
                            float(value), expected, rel_tol=1e-9, abs_tol=1e-8
                        )
        assert (
            reopened.db.series.count_documents(
                dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_intrabar_minutes_persist_reopen_and_match_hourly_annexes(real_store):
    import math
    from pathlib import Path
    from candlelab.domain.analysis import AnalysisRequest

    reference = json.loads(
        (Path(__file__).parent / "fixtures/report_intrabar_reference.json").read_text()
    )
    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(
        json.dumps(reference["candles"]).encode(), "minutes.json", "BTCUSDT", "1m"
    )
    sess = real_store.create_session(
        dict(
            name="Intrabar analysis",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    request = AnalysisRequest(
        indicators=[
            dict(key="node" + str(i), indicator_id=case["id"])
            for i, case in enumerate(reference["cases"])
        ]
    )
    run = service.analyze(sess["id"], request, "intrabar-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert final["status"] == "completed" and final["summary"] is None
        assert final["parameters"] == dict(indicators_json=request.model_dump_json())
        points = [
            d["point"]
            for d in reopened.db.series.find(dict(run_id=run["id"], kind="indicators")).sort(
                "open_time_ms", 1
            )
        ]
        assert len(points) == 1500 and all(
            set(p["values"]) == set(final["series_metadata"]) for p in points
        )
        for index, case in enumerate(reference["cases"]):
            for field, series in case["series"].items():
                for point, expected in zip(points, series):
                    value = point["values"][f"node{index}__{field}"]
                    if expected is None:
                        assert value is None
                    else:
                        assert value is not None and math.isclose(
                            float(value), expected, rel_tol=1e-9, abs_tol=1e-8
                        )
        assert sum(p["values"]["node2__close"] is not None for p in points) == 25
        assert points[1499]["values"]["node2__open"] == "0"
        assert (
            reopened.db.series.count_documents(
                dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_geometry_analysis_persists_online_references_and_origin_times(real_store):
    import math
    from pathlib import Path
    from candlelab.domain.analysis import AnalysisRequest

    reference = json.loads(
        (Path(__file__).parent / "fixtures/report_geometry_reference.json").read_text()
    )
    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(
        json.dumps(reference["candles"]).encode(), "geometry.json", "BTCUSDT", "1h"
    )
    sess = real_store.create_session(
        dict(
            name="Causal geometry", dataset_id=dataset["id"], initial_cash="1000", fee_rate="0.001"
        )
    )
    request = AnalysisRequest(
        indicators=[
            dict(key="node" + str(i), indicator_id=case["id"])
            for i, case in enumerate(reference["cases"])
        ]
    )
    run = service.analyze(sess["id"], request, "geometry-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert final["status"] == "completed" and final["summary"] is None
        assert final["parameters"] == dict(indicators_json=request.model_dump_json())
        points = [
            d["point"]
            for d in reopened.db.series.find(dict(run_id=run["id"], kind="indicators")).sort(
                "open_time_ms", 1
            )
        ]
        assert len(points) == 1200 and all(
            set(p["values"]) == set(final["series_metadata"]) for p in points
        )
        for index, case in enumerate(reference["cases"]):
            for field, series in case["series"].items():
                for point, expected in zip(points, series):
                    value = point["values"][f"node{index}__{field}"]
                    if expected is None:
                        assert value is None
                    else:
                        assert value is not None and math.isclose(
                            float(value), expected, rel_tol=1e-9, abs_tol=1e-8
                        )
        assert any(p["values"]["node0__a_time_ms"] is not None for p in points)
        assert (
            reopened.db.series.count_documents(
                dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_calendar_seasonality_reopens_monthly_statistics(real_store):
    import gzip
    import math
    from pathlib import Path
    from candlelab.domain.analysis import AnalysisRequest

    reference = json.loads(
        gzip.decompress(
            (Path(__file__).parent / "fixtures/report_calendar_reference.json.gz").read_bytes()
        )
    )
    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(
        json.dumps(reference["candles"]).encode(), "calendar.json", "BTCUSDT", "1h"
    )
    sess = real_store.create_session(
        dict(
            name="Calendário real", dataset_id=dataset["id"], initial_cash="1000", fee_rate="0.001"
        )
    )
    request = AnalysisRequest(
        indicators=[
            dict(key="jan", indicator_id="SEASONALITY_MONTH@1"),
            dict(key="ano", indicator_id="SEASONALITY_CALENDAR@1"),
        ]
    )
    run = service.analyze(sess["id"], request, "calendar-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert final["status"] == "completed" and final["summary"] is None
        assert final["series_metadata"] == run["series_metadata"]
        assert final["parameters"] == dict(indicators_json=request.model_dump_json())
        query = dict(run_id=run["id"], kind="indicators")
        assert reopened.db.series.count_documents(query) == len(reference["candles"])
        point = reopened.db.series.find_one(query, sort=[("open_time_ms", -1)])["point"]
        assert point["values"]["jan__sample_count"] == "2"
        assert len(point["values"]) == 41
        for case in reference["calendar_cases"]:
            for metric in ("sample_count", "mean_return_pct", "stddev_sample_pct"):
                value = point["values"][f"ano__m{case['month']:02d}_{metric}"]
                expected_value = case[metric]
                if expected_value is None:
                    assert value is None
                else:
                    assert value is not None and math.isclose(
                        float(value), expected_value, rel_tol=1e-9, abs_tol=1e-8
                    )

        expected = reference["cases"][0]
        for field in ("mean_return_pct", "stddev_sample_pct"):
            assert math.isclose(
                float(point["values"]["jan__" + field]), expected[field], rel_tol=1e-9, abs_tol=1e-8
            )
        assert (
            reopened.db.series.count_documents(
                dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_prior_day_profile_reopens_annex_levels(real_store):
    import gzip
    import math
    from pathlib import Path
    from candlelab.domain.analysis import AnalysisRequest

    reference = json.loads(
        gzip.decompress(
            (Path(__file__).parent / "fixtures/report_profile_reference.json.gz").read_bytes()
        )
    )
    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(
        json.dumps(reference["candles"]).encode(), "profile.json", "BTCUSDT", "1m"
    )
    sess = real_store.create_session(
        dict(
            name="Perfil diário real",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    request = AnalysisRequest(
        indicators=[dict(key="perfil", indicator_id="PRIOR_DAY_VOLUME_PROFILE@1")]
    )
    run = service.analyze(sess["id"], request, "profile-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert final["status"] == "completed" and final["summary"] is None
        assert final["series_metadata"] == run["series_metadata"]
        assert final["parameters"] == dict(indicators_json=request.model_dump_json())
        points = [
            d["point"]
            for d in reopened.db.series.find(dict(run_id=run["id"], kind="indicators")).sort(
                "open_time_ms", 1
            )
        ]
        assert len(points) == 1560
        assert all(all(v is None for v in p["values"].values()) for p in points[:1440])
        for field, expected in reference["expected"].items():
            actual = points[-1]["values"]["perfil__" + field]
            assert actual is not None and math.isclose(
                float(actual), expected, rel_tol=1e-9, abs_tol=1e-8
            )
        assert (
            reopened.db.series.count_documents(
                dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_bar_ratio_reopens_annex_ratio_and_counts(real_store):
    import gzip
    import math
    from pathlib import Path
    from candlelab.domain.analysis import AnalysisRequest

    reference = json.loads(
        gzip.decompress(
            (Path(__file__).parent / "fixtures/report_bar_ratio_reference.json.gz").read_bytes()
        )
    )
    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(
        json.dumps(reference["candles"]).encode(), "bar-ratio.json", "BTCUSDT", "1h"
    )
    sess = real_store.create_session(
        dict(
            name="Razão de candles real",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    request = AnalysisRequest(
        indicators=[dict(key="barras", indicator_id="ADVANCE_DECLINE_BARS@1")]
    )
    run = service.analyze(sess["id"], request, "bar-ratio-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert final["status"] == "completed" and final["summary"] is None
        assert final["series_metadata"] == run["series_metadata"]
        assert final["parameters"] == dict(indicators_json=request.model_dump_json())
        points = [
            d["point"]
            for d in reopened.db.series.find(dict(run_id=run["id"], kind="indicators")).sort(
                "open_time_ms", 1
            )
        ]
        assert len(points) == 1200
        for i, point in enumerate(points):
            assert set(point["values"]) == set(final["series_metadata"])
            for field, expected_values in reference["series"].items():
                value = point["values"]["barras__" + field]
                expected = expected_values[i]
                if expected is None:
                    assert value is None
                else:
                    assert value is not None and math.isclose(
                        float(value), expected, rel_tol=1e-9, abs_tol=1e-8
                    )
        assert (
            reopened.db.series.count_documents(
                dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_zigzag_reopens_causal_states_and_origin_times(real_store):
    import gzip
    import math
    from pathlib import Path
    from candlelab.domain.analysis import AnalysisRequest

    reference = json.loads(
        gzip.decompress(
            (Path(__file__).parent / "fixtures/report_zigzag_reference.json.gz").read_bytes()
        )
    )
    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(
        json.dumps(reference["candles"]).encode(), "zigzag.json", "BTCUSDT", "1h"
    )
    sess = real_store.create_session(
        dict(
            name="Zigzag online real",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    request = AnalysisRequest(indicators=[dict(key="zig", indicator_id="ZIGZAG_CONFIRMED@1")])
    run = service.analyze(sess["id"], request, "zigzag-analysis")
    assert Worker(real_store).once()
    reopened = MongoStore(real_store.settings)
    try:
        final = reopened.run(run["id"])
        assert final["status"] == "completed" and final["summary"] is None
        assert final["series_metadata"] == run["series_metadata"] and final["parameters"] == dict(
            indicators_json=request.model_dump_json()
        )
        points = [
            d["point"]
            for d in reopened.db.series.find(dict(run_id=run["id"], kind="indicators")).sort(
                "open_time_ms", 1
            )
        ]
        assert len(points) == 1200
        for i, point in enumerate(points):
            assert set(point["values"]) == set(final["series_metadata"])
            for field, expected_values in reference["series"].items():
                value = point["values"]["zig__" + field]
                expected = expected_values[i]
                if expected is None:
                    assert value is None
                else:
                    assert value is not None and math.isclose(
                        float(value), expected, rel_tol=1e-9, abs_tol=1e-8
                    )
        assert (
            reopened.db.series.count_documents(
                dict(run_id=run["id"], kind={"$in": ["events", "equity", "ledger"]})
            )
            == 0
        )
    finally:
        reopened.client.close()


def test_consolidated_external_observations_persist_with_unavailable_consensus(real_store):
    import gzip
    from pathlib import Path
    from candlelab.domain.analysis import AnalysisRequest

    ref = json.loads(
        gzip.decompress(
            (Path(__file__).parent / "fixtures/report_external_reference.json.gz").read_bytes()
        )
    )
    service = Service(real_store.settings, real_store, None)
    data = ref["candles"][-240:]
    dataset = service.upload(json.dumps(data).encode(), "external-real.json", "BTCUSDT", "1h")
    sess = real_store.create_session(
        dict(
            name="External consolidated",
            dataset_id=dataset["id"],
            initial_cash="1000",
            fee_rate="0.001",
        )
    )
    body = AnalysisRequest(
        indicators=[
            dict(
                key="oi",
                indicator_id="OPEN_INTEREST@1",
                parameters=dict(snapshot_json=json.dumps(ref["oi"])),
            ),
            dict(key="moon", indicator_id="MOON_PHASES@1", parameters={}),
            dict(key="targets", indicator_id="ANALYST_PRICE_TARGET@1", parameters={}),
        ]
    )
    run = service.analyze(sess["id"], body, "external-real")
    assert Worker(real_store).once()
    final = real_store.run(run["id"])
    assert final["status"] == "completed", final["error"]
    reopened = MongoStore(real_store.settings)
    try:
        series = list(
            reopened.db.series.find({"run_id": run["id"], "kind": "indicators"}).sort("seq", 1)
        )
        assert len(series) == 240
        expected = next(iter(ref["annex"]["74"]["series"].values()))[-1]
        assert abs(float(series[-1]["point"]["values"]["oi__quantity"]) - expected) < 1e-8
        assert all(row["point"]["values"]["targets__mean"] is None for row in series)
        assert final["diagnostics"] == ["NO_VALID_VALUES:targets"]
    finally:
        reopened.client.close()


def test_consolidated_uniform_intrabar_contract_persists_real_ledger(real_store):
    import gzip
    from pathlib import Path
    from decimal import Decimal as D
    from candlelab.schemas import RunRequest

    ref = json.loads(
        gzip.decompress(
            (
                Path(__file__).parent / "fixtures/report_intrabar_profile_reference.json.gz"
            ).read_bytes()
        )
    )
    service = Service(real_store.settings, real_store, None)
    minute = service.upload(json.dumps(ref["candles"]).encode(), "minute.json", "BTCUSDT", "1m")
    primary = service.upload(json.dumps(ref["primary"]).encode(), "hour.json", "BTCUSDT", "1h")
    sess = real_store.create_session(
        dict(
            name="Uniform intrabar", dataset_id=primary["id"], initial_cash="1000", fee_rate="0.001"
        )
    )
    run = service.run(
        sess["id"],
        RunRequest(
            strategy_id="SMA_CROSS@1",
            parameters=dict(short_window=2, long_window=3),
            execution=dict(
                intrabar_dataset_id=minute["id"], stop_loss_pct="1", take_profit_pct="2"
            ),
        ),
        "uniform-real",
    )
    assert Worker(real_store).once()
    final = real_store.run(run["id"])
    assert final["status"] == "completed", final["error"]
    assert final["summary"]["final_position_qty"] == "0"
    ledger = [
        r["point"]
        for r in real_store.db.series.find({"run_id": run["id"], "kind": "ledger"}).sort("seq", 1)
    ]
    assert sum(D(r["cash_delta"]) for r in ledger) == D(final["summary"]["final_cash"])
    assert final["policy"]["intrabar_content_hash"] == minute["content_hash"]


def test_worker_metrics_cancel_and_queue_stats_with_real_mongodb(real_store, rows):
    settings = real_store.settings.model_copy(update={"queue_redis_url": ""})
    service = Service(settings, real_store, None)
    dataset = service.upload(json.dumps(rows).encode(), "test.json", "BTCUSDT", "5m")
    sess = real_store.create_session(
        {
            "dataset_id": dataset["id"],
            "name": "test",
            "initial_cash": "1000",
            "fee_rate": "0.001",
        }
    )
    from candlelab.schemas import RunRequest

    request = RunRequest(
        strategy_id="SMA_CROSS@1", parameters={"short_window": 2, "long_window": 3}
    )
    first = service.run(sess["id"], request, None)
    second = service.run(sess["id"], request, None)
    real_store.cancel_run(second["id"])
    assert Worker(real_store).once()
    assert not Worker(real_store).once()
    run = real_store.run(first["id"])
    assert run["metrics"]["candles_read"] == len(rows)
    assert run["first_started_at"] and run["worker_id"]
    stats = real_store.worker_queue_stats()
    assert stats["counts"]["completed"] == 1
    assert stats["counts"]["cancelled"] == 1
    assert stats["average_completed_metrics"]["compute_seconds"] > 0


@pytest.mark.parametrize("identifier", ["TV_BOLLINGER_DIRECTED_STOP@1", "TV_PRICE_CHANNEL@1"])
def test_strategy_alias_configuration_reopens_exact_results(real_store, rows, identifier):
    from candlelab.domain.engine import simulate
    from decimal import Decimal as D

    service = Service(real_store.settings, real_store, None)
    dataset = service.upload(json.dumps(rows).encode(), "strategy-alias.json", "BTCUSDT", "5m")
    app = create_app(real_store.settings, real_store, None)
    with TestClient(app) as client:
        sess = session(client, dataset["id"]).json()
        values = {"warmup_bars": 0}
        values.update(
            {"period": 2, "direction": 1}
            if "BOLLINGER" in identifier
            else {"lookback": 1, "tick": "0"}
        )
        created = client.post(
            "/api/v1/strategy-combinations",
            json={
                "name": "Historical alias",
                "kind": "strategy",
                "strategy_id": identifier,
                "parameters": values,
            },
        )
        assert created.status_code == 201, created.text
        configuration = created.json()
        path = f"/api/v1/sessions/{sess['id']}/runs"
        response = client.post(
            path,
            json={"combination_id": configuration["id"]},
            headers={"Idempotency-Key": "alias-integration"},
        )
        assert response.status_code == 202, response.text
        run = response.json()
        assert Worker(real_store).once()
        assert (
            client.post(
                path,
                json={"combination_id": configuration["id"]},
                headers={"Idempotency-Key": "alias-integration"},
            ).json()["id"]
            == run["id"]
        )
        final = real_store.run(run["id"])
        assert final["status"] == "completed"
        assert final["strategy_id"] == identifier
        assert final["combination_snapshot"]["strategy_id"] == identifier
        expected = simulate(
            real_store.candles(dataset["id"]),
            identifier,
            final["parameters"],
            D(sess["initial_cash"]),
            D(sess["fee_rate"]),
            D(final["policy"]["quantity_step"]),
        )
        assert final["summary"] == expected["summary"]
        points = [
            row["point"]
            for row in real_store.db.series.find({"run_id": run["id"], "kind": "indicators"}).sort(
                "seq", 1
            )
        ]
        assert points == expected["indicators"]
