import json
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D
import pytest
from candlelab.domain.analysis import simulate_analysis
from candlelab.domain.candles import parse_candles
from candlelab.domain.engine import simulate
from candlelab.domain.errors import AppError
from candlelab.worker import Worker
from conftest import upload, session
from test_ranking_combinations import definition, observations
from test_tutorial import candles, auxiliary


def aligned_data(count=2500, step=60000):
    return parse_candles(
        [
            [
                i * step,
                str(100 + i % 17),
                str(102 + i % 17),
                str(98 + i % 17),
                str(101 + i % 17),
                "10",
                (i + 1) * step - 1,
                "1000",
                1,
                "5",
                "500",
                "0",
            ]
            for i in range(count)
        ],
        "1m",
        count,
    )


def test_timeframe_ratings_matches_independent_closed_aggregation_and_is_causal():
    data = aligned_data(2500)
    parameters = dict(
        indicators=[
            dict(
                key="mtf",
                indicator_id="TECHNICAL_RATINGS_MTF@1",
                parameters=dict(timeframes_json='["5m","15m"]'),
            )
        ]
    )
    result = simulate_analysis(data, parameters)
    aggregate = []
    for start in range(0, 2500, 5):
        part = data[start : start + 5]
        aggregate.append(
            replace(
                part[0],
                high=max(c.high for c in part),
                low=min(c.low for c in part),
                close=part[-1].close,
                close_time_ms=part[-1].close_time_ms,
                base_volume=sum(c.base_volume for c in part),
            )
        )
    expected = simulate_analysis(
        aggregate,
        dict(indicators=[dict(key="one", indicator_id="TECHNICAL_RATINGS@2", parameters={})]),
    )
    for i, row in enumerate(result["indicators"]):
        closed = (i + 1) // 5 - 1
        values = row["values"]
        for metric in ["rating", "ma_rating", "oscillator_rating"]:
            assert values["mtf__tf_5m_" + metric] == (
                expected["indicators"][closed]["values"]["one__" + metric] if closed >= 0 else None
            )
        assert values["mtf__tf_5m_closed_at_ms"] == (
            str((closed + 1) * 300000 - 1) if closed >= 0 else None
        )
    assert result["indicators"][-1]["values"]["mtf__tf_5m_rating"] is not None
    assert simulate_analysis(data[:1247], parameters)["indicators"] == result["indicators"][:1247]
    partial = simulate_analysis(data[1:6], parameters)["indicators"]
    assert all(p["values"]["mtf__tf_5m_closed_at_ms"] is None for p in partial)


def test_timeframe_rejects_lower_and_repeated_timeframes():
    from candlelab.domain.indicators.ratings_timeframes import TimeframeRatingsParameters

    with pytest.raises(ValueError):
        TimeframeRatingsParameters(timeframes_json='["1h","1h"]')
    data = [
        replace(c, open_time_ms=i * 3600000, close_time_ms=(i + 1) * 3600000 - 1)
        for i, c in enumerate(candles([100, 101]))
    ]
    with pytest.raises(AppError):
        simulate_analysis(
            data,
            dict(
                indicators=[
                    dict(
                        key="x",
                        indicator_id="TECHNICAL_RATINGS_MTF@1",
                        parameters=dict(timeframes_json='["5m"]'),
                    )
                ]
            ),
        )


def quarter_rows(rows):
    raw = json.loads(json.dumps(rows))
    start = int(datetime(2026, 3, 31, 23, 30, tzinfo=timezone.utc).timestamp() * 1000)
    for i, row in enumerate(raw):
        row[0] = start + i * 300000
        row[6] = row[0] + 299999
    return raw


@pytest.mark.parametrize("saved", [False, True])
def test_quarterly_slices_nested_auxiliary_sources_and_retry_is_idempotent(
    client, store, rows, saved
):
    raw = quarter_rows(rows)
    ds = upload(client, raw).json()
    sess = session(client, ds["id"]).json()
    combo = definition(observations(raw), nested=True)
    if saved:
        r = client.post("/api/v1/strategy-combinations", json=combo)
        assert r.status_code == 201, r.text
        body = dict(combination_id=r.json()["id"])
    else:
        body = dict(
            strategy_id="CUSTOM_COMBINATION@1", parameters=dict(definition_json=json.dumps(combo))
        )
    path = f"/api/v1/sessions/{sess['id']}/quarterly-runs"
    headers = {"Idempotency-Key": "nested-quarters"}
    result = client.post(path, json=body, headers=headers)
    assert result.status_code == 202, result.text
    items = result.json()["items"]
    assert len(items) == 2
    assert client.post(path, json=body, headers=headers).json() == result.json()
    from candlelab.domain.combinations import auxiliary_sources

    for _ in items:
        assert Worker(store).once()
    for item in items:
        run = item["run"]
        child = store.session(item["session_id"])
        times = {c.open_time_ms for c in store.candles(child["dataset_id"])}
        sources = list(auxiliary_sources(run["strategy_id"], run["parameters"]))
        assert sources
        assert all(
            {r["open_time_ms"] for r in json.loads(p["auxiliary_json"])} == times
            for _, p in sources
        )
        done = store.run(run["id"])
        assert done["status"] == "completed", done["error"]
        assert done["summary"]["final_position_qty"] == "0"


def test_quarterly_native_auxiliary_engine_liquidates_and_rejects_missing_before_side_effect(
    client, store, rows
):
    raw = quarter_rows(rows)
    ds = upload(client, raw).json()
    sess = session(client, ds["id"]).json()
    source = [
        dict(open_time_ms=r[0], probability="0.9", trained_until_ms=r[0] - 1, model_id="test-only")
        for r in raw
    ]
    body = dict(
        strategy_id="MACHINE_LEARNING@1", parameters=dict(auxiliary_json=json.dumps(source))
    )
    path = f"/api/v1/sessions/{sess['id']}/quarterly-runs"
    bad = {**body, "parameters": dict(auxiliary_json=json.dumps(source[:-1]))}
    before = store.db.sessions.count_documents({})
    result = client.post(path, json=bad, headers={"Idempotency-Key": "bad"})
    assert result.status_code == 422
    assert store.db.sessions.count_documents({}) == before
    result = client.post(path, json=body, headers={"Idempotency-Key": "native"})
    assert result.status_code == 202, result.text
    for _ in result.json()["items"]:
        assert Worker(store).once()
    for item in result.json()["items"]:
        assert item["run"]["policy"]["forced_end_policy"] == "liquidate"
        run = store.run(item["run"]["id"])
        assert run["status"] == "completed", run["error"]
        assert run["summary"]["buy_fills"] > 0 and run["summary"]["final_position_qty"] == "0"
        assert any(
            e["point"].get("reason") == "END_LIQUIDATION"
            for e in store.db.series.find({"run_id": run["id"], "kind": "events"})
        )


def test_native_pairs_terminal_liquidation_closes_both_legs_and_reconciles():
    data = candles([100] * 20 + [80, 80])
    p = dict(period=10, entry_z="1", stop_z="5", auxiliary_json=json.dumps(auxiliary(data)))
    args = (data, "PAIRS_TRADING@1", p, D(1000), D(".001"), D(".000001"))
    old = simulate(*args)
    assert D(old["summary"]["final_position_qty"]) > 0
    result = simulate(*args, end_policy="liquidate")
    s = result["summary"]
    assert s["final_position_qty"] == "0" and s["final_position_value"] == "0"
    assert D(s["final_equity"]) - D(1000) == D(s["realized_pnl"])
    fills = [
        e for e in result["events"] if e.get("reason") == "END_LIQUIDATION" and e["kind"] == "fill"
    ]
    assert {(e["asset"], e["side"]) for e in fills} == {("BTC", "SELL"), ("ETH", "BUY")}
    assert all(e["occurred_at_ms"] == data[-1].close_time_ms for e in fills)


def test_mock_price_target_diagnostic_persists_with_causal_series():
    data = candles([100, 101, 102])
    row = dict(
        published_at_ms=data[1].open_time_ms,
        horizon_end_ms=data[-1].close_time_ms + 1,
        symbol="BTCUSDT",
        currency="USDT",
        low="60",
        mean="70",
        high="80",
        analyst_count=3,
        provider="MOCK — fictício",
        source_url="https://example.invalid/mock",
    )
    result = simulate_analysis(
        data,
        dict(
            indicators=[
                dict(
                    key="demo",
                    indicator_id="ANALYST_PRICE_TARGET@1",
                    parameters=dict(source="MOCK_PRICE_TARGET@1", snapshot_json=json.dumps([row])),
                )
            ]
        ),
    )
    assert result["diagnostics"] == ["MOCK_PRICE_TARGET:demo"]
    assert result["indicators"][0]["values"]["demo__mean"] is None
    assert result["indicators"][-1]["values"]["demo__mean"] == "70"
