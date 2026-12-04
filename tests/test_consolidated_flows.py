import json
from datetime import datetime, timezone
from decimal import Decimal as D, localcontext
from candlelab.domain.numbers import INDICATOR_CONTEXT
from candlelab.domain.indicators.full_ratings import MA_VOTES
from candlelab.domain.analysis import simulate_analysis
from candlelab.domain.strategies import resolve
from candlelab.worker import Worker
from conftest import upload, session
from test_tutorial import candles


def test_full_ratings_group_means_and_historical_ma_preserved():
    data = candles([100 + i % 31 for i in range(260)])
    p = dict(
        indicators=[
            dict(key="full", indicator_id="TECHNICAL_RATINGS@2", parameters={}),
            dict(key="old", indicator_id="TECHNICAL_RATINGS_MA@1", parameters={}),
        ]
    )
    result = simulate_analysis(data, p)
    for row in result["indicators"]:
        values = row["values"]
        for key in values:
            if key.startswith("old__") and key not in {"old__rating", "old__ichimoku_vote"}:
                assert values[key] == values[key.replace("old__", "full__")]
        if values["full__rating"] is not None:
            with localcontext(INDICATOR_CONTEXT):
                assert (
                    D(values["full__rating"])
                    == (D(values["full__ma_rating"]) + D(values["full__oscillator_rating"])) / 2
                )
    assert result["indicators"][-1]["values"]["full__rating"] is not None
    assert simulate_analysis(data[:100], p)["indicators"] == result["indicators"][:100]
    spec, parameters = resolve("TV_TECHNICAL_RATINGS@2", {})
    assert parameters.group == "all" and spec.factory(parameters).spec.number == 21


def test_linked_comparison_dataset_snapshot_and_worker(client, store, rows):
    btc = upload(client, rows).json()
    eth = upload(client, rows, symbol="ethusdt").json()
    sess = session(client, btc["id"]).json()
    body = dict(
        indicators=[
            dict(key="corr", indicator_id="RETURN_CORRELATION@1", parameters=dict(period=2))
        ],
        dataset_sources=dict(corr=dict(ETHUSDT=eth["id"])),
    )
    response = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=body)
    assert response.status_code == 202, response.text
    run = response.json()
    snapshot = json.loads(run["parameters"]["indicators_json"])
    assert len(json.loads(snapshot["indicators"][0]["parameters"]["comparison_json"])) == len(rows)
    assert (
        json.loads(run["policy"]["analysis_sources"])["corr"]["ETHUSDT"]["content_hash"]
        == eth["content_hash"]
    )
    assert Worker(store).once()
    assert client.get("/api/v1/runs/" + run["id"]).json()["status"] == "completed"


def test_quarterly_sessions_independent_liquidated_and_idempotent(client, store, rows):
    data = json.loads(json.dumps(rows))
    start = int(datetime(2026, 3, 31, 23, 55, tzinfo=timezone.utc).timestamp() * 1000)
    for i, row in enumerate(data):
        row[0] = start + i * 300000
        row[6] = row[0] + 299999
    dataset = upload(client, data).json()
    sess = session(client, dataset["id"]).json()
    path = f"/api/v1/sessions/{sess['id']}/quarterly-runs"
    body = dict(strategy_id="SMA_CROSS@1", parameters=dict(short_window=2, long_window=3))
    response = client.post(path, json=body, headers={"Idempotency-Key": "quarters"})
    assert response.status_code == 202, response.text
    result = response.json()
    assert [item["quarter"] for item in result["items"]] == ["2026-Q1", "2026-Q2"]
    assert all(item["partial"] for item in result["items"])
    assert client.post(path, json=body, headers={"Idempotency-Key": "quarters"}).json() == result
    for item in result["items"]:
        child = client.get("/api/v1/sessions/" + item["session_id"]).json()
        assert child["initial_cash"] == sess["initial_cash"]
        assert json.loads(item["run"]["policy"]["execution_profile"])["end_policy"] == "liquidate"
    assert Worker(store).once() and Worker(store).once()
    for item in result["items"]:
        final = client.get("/api/v1/runs/" + item["run"]["id"]).json()
        assert final["status"] == "completed", final["error"]
        assert (
            final["summary"]["initial_cash"] == "1000"
            and final["summary"]["final_position_qty"] == "0"
        )


def test_full_ratings_uses_published_cloud_at_current_bar_and_preserves_v1():
    for direction in (1, -1):
        data = candles([1000 + direction * i for i in range(260)])
        result = simulate_analysis(
            data,
            dict(
                indicators=[
                    dict(key="full", indicator_id="TECHNICAL_RATINGS@2", parameters={}),
                    dict(key="old", indicator_id="TECHNICAL_RATINGS_MA@1", parameters={}),
                ]
            ),
        )
        last = result["indicators"][-1]["values"]
        assert D(last["full__ichimoku_vote"]) == direction
        assert D(last["old__ichimoku_vote"]) == 0
        with localcontext(INDICATOR_CONTEXT):
            votes = [D(last["full__" + name]) for name in MA_VOTES]
            assert D(last["full__ma_rating"]) == sum(votes) / 15
