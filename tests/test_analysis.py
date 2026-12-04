"""Independent calculations use the production graph and never create trades."""

import json
from decimal import Decimal as D
import pytest
from candlelab.domain.analysis import (
    ANALYSIS_ID,
    AnalysisRequest,
    analysis_metadata,
    simulate_analysis,
)
from candlelab.domain.indicators.runtime import REGISTRY, IndicatorGraph
from candlelab.domain.engine import simulate
from candlelab.domain.errors import AppError
from candlelab.worker import Worker
from conftest import upload, session
from test_tutorial import candles


def comparison_parameters(indicator_id, data):
    if indicator_id.startswith("BREADTH_"):
        return {
            "universe_json": '["BTCUSDT","ETHUSDT"]',
            "snapshot_json": json.dumps(
                [
                    dict(
                        open_time_ms=c.open_time_ms,
                        close_time_ms=c.close_time_ms,
                        assets={
                            symbol: dict(close=str(c.close), quote_volume=str(c.quote_volume))
                            for symbol in ["BTCUSDT", "ETHUSDT"]
                        },
                    )
                    for c in data
                ]
            ),
        }
    if indicator_id not in {"RETURN_CORRELATION@1", "CORRELATION@2"}:
        return {}
    return {
        "comparison_json": json.dumps(
            [
                dict(open_time_ms=c.open_time_ms, close_time_ms=c.close_time_ms, close=str(c.close))
                for c in data
            ]
        )
    }


def selection(indicator_id="SMA@1", key="average", **parameters):
    return dict(key=key, indicator_id=indicator_id, parameters=parameters)


@pytest.mark.parametrize("key", list(REGISTRY))
def test_all_registered_indicators_match_direct_graph_with_complete_metadata(key):
    data = candles([D(100) + D(i % 23) / 10 for i in range(250)])
    parameters = comparison_parameters(key, data)
    p = AnalysisRequest(indicators=[selection(key, **parameters)]).model_dump()
    result = simulate(data, ANALYSIS_ID, p, D(1000), D(".001"), D(".000001"))
    graph = IndicatorGraph()
    for c, point in zip(data, result["indicators"]):
        assert point["open_time_ms"] == c.open_time_ms
        expected = graph.read(key, parameters, c)
        assert {
            k.split("__", 1)[1]: None if v is None else D(v) for k, v in point["values"].items()
        } == expected
    assert set(result["indicators"][-1]["values"]) == set(
        analysis_metadata(AnalysisRequest.model_validate(p))
    )
    assert result["summary"] is None
    assert all(result[k] == [] for k in ["events", "equity", "ledger", "evaluations"])


def test_repeated_formula_keeps_separate_parameters_and_is_causal():
    data = candles(range(100, 115))
    p = AnalysisRequest(
        indicators=[selection(period=2), selection(key="long", period=4)]
    ).model_dump()
    full = simulate_analysis(data, p)
    assert simulate_analysis(iter(data[:7]), p)["indicators"] == full["indicators"][:7]
    assert full["indicators"][1]["values"] == {"average__value": "100.5", "long__value": None}
    assert full["indicators"][3]["values"] == {"average__value": "102.5", "long__value": "101.5"}


@pytest.mark.parametrize(
    "payload",
    [
        {"indicators": []},
        {"indicators": [selection(key=f"a{i}") for i in range(9)]},
        {"indicators": [selection(), selection()]},
        {"indicators": [selection("UNKNOWN@1")]},
        {"indicators": [selection(key="bad__field!")]},
        {"indicators": [selection(period=True)]},
        {"indicators": [selection(period=0)]},
        {"indicators": [selection(unexpected=2)]},
        {"indicators": [selection()], "strategy_id": "SMA_CROSS@1"},
    ],
)
def test_invalid_selection_is_rejected_before_queuing(client, store, rows, payload):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=payload)
    assert response.status_code == 422, response.text
    assert store.db.runs.count_documents({}) == 0


def test_http_worker_idempotency_and_pagination(client, store, rows):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    path = f"/api/v1/sessions/{sess['id']}/analyses"
    body = {"indicators": [selection(period=2), selection("RSI@1", key="rsi", period=3)]}
    queued = client.post(path, json=body, headers={"Idempotency-Key": "analysis"})
    assert queued.status_code == 202, queued.text
    run = queued.json()
    assert run["kind"] == "analysis" and run["summary"] is None
    assert run["policy"]["execution_policy"] == "NO_ORDERS@1"
    assert run["policy"]["engine_version"] == "CANDLELAB_ANALYSIS@1"
    assert run["parameters"] == {
        "indicators_json": AnalysisRequest.model_validate(body).model_dump_json()
    }
    assert run["series_metadata"]["average__value"]["pane"] == "price"
    assert run["series_metadata"]["rsi__value"]["bounds"] == [0, 100]
    assert (
        client.post(path, json=body, headers={"Idempotency-Key": "analysis"}).json()["id"]
        == run["id"]
    )
    assert (
        client.post(
            path, json={"indicators": [selection()]}, headers={"Idempotency-Key": "analysis"}
        ).status_code
        == 409
    )
    assert client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators").status_code == 409
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed" and final["summary"] is None
    assert final["series_metadata"] == run["series_metadata"]
    for kind in ["events", "equity"]:
        assert client.get(f"/api/v1/runs/{run['id']}/series?kind={kind}").json()["items"] == []
    first = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators&limit=2").json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = client.get(
        f"/api/v1/runs/{run['id']}/series",
        params={"kind": "indicators", "cursor": first["next_cursor"], "limit": 2},
    ).json()
    assert first["items"][0]["open_time_ms"] < second["items"][0]["open_time_ms"]
    assert (
        client.get(f"/api/v1/sessions/{sess['id']}/runs").json()["items"][0]["kind"] == "analysis"
    )
    assert (
        client.post(
            f"/api/v1/sessions/{sess['id']}/runs",
            json={"strategy_id": ANALYSIS_ID, "parameters": body},
        ).status_code
        == 422
    )
    assert client.delete("/api/v1/runs/" + run["id"]).status_code == 204
    assert store.db.series.count_documents({"run_id": run["id"]}) == 0


def test_empty_data_is_rejected_and_absent_warmup_is_reported():
    p = AnalysisRequest(indicators=[selection(period=20)])
    with pytest.raises(AppError):
        simulate_analysis([], p.model_dump())
    result = simulate_analysis(candles([100, 101]), p.model_dump())
    assert result["diagnostics"] == ["NO_VALID_VALUES:average"]


def test_separate_panes_and_timestamp_semantics():
    request = AnalysisRequest(
        indicators=[
            selection("KELTNER@1"),
            selection("PIVOTS@1", key="pivots"),
            selection("DMI@1", key="dmi"),
        ]
    )
    metadata = analysis_metadata(request)
    assert metadata["average__upper"]["pane"] == "price"
    assert metadata["average__atr"]["pane"] == "average_atr"
    assert metadata["pivots__pivot_time_ms"]["unit"] == "timestamp_ms"
    assert metadata["dmi__adx"]["bounds"] == [0, 100]
    assert metadata["dmi__atr"]["pane"] != "dmi"


@pytest.mark.parametrize("indicator_id", list(REGISTRY))
def test_output_subset_matches_full_calculation(indicator_id):
    output = REGISTRY[indicator_id].outputs[-1]
    data = candles(range(100, 350))
    parameters = comparison_parameters(indicator_id, data)
    raw = {"indicators": [selection(indicator_id, **parameters)]}
    subset = {"indicators": [{**selection(indicator_id, **parameters), "outputs": [output]}]}
    full = simulate_analysis(data, raw)
    chosen = simulate_analysis(data, subset)
    assert [p["values"] for p in chosen["indicators"]] == [
        {"average__" + output: p["values"]["average__" + output]} for p in full["indicators"]
    ]
    assert set(analysis_metadata(AnalysisRequest.model_validate(subset))) == {"average__" + output}


@pytest.mark.parametrize("outputs", [[], ["unknown"], ["macd", "macd"], [False]])
def test_invalid_outputs_are_rejected_before_queuing(client, store, rows, outputs):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={"indicators": [{**selection("MACD@2"), "outputs": outputs}]},
    )
    assert response.status_code == 422, response.text
    assert store.db.runs.count_documents({}) == 0


def test_old_snapshot_and_canonical_order_remain_stable():
    old = '{"indicators":[{"key":"average","indicator_id":"MACD@2","parameters":{"fast":12,"slow":26,"signal":9}}]}'
    assert AnalysisRequest.model_validate_json(old).model_dump_json() == old
    full = {"indicators": [{**selection("MACD@2"), "outputs": ["histogram", "signal", "macd"]}]}
    assert AnalysisRequest.model_validate(full).model_dump_json() == old
    subset = AnalysisRequest.model_validate(
        {"indicators": [{**selection("MACD@2"), "outputs": ["histogram", "macd"]}]}
    )
    assert subset.indicators[0].outputs == ["macd", "histogram"]


def test_diagnostics_depend_on_selected_outputs():
    p = {"indicators": [{**selection("DMI@1", period=2), "outputs": ["adx"]}]}
    result = simulate_analysis(candles([100] * 10), p)
    assert result["diagnostics"] == ["NO_VALID_VALUES:average"]
    assert all(point["values"] == {"average__adx": None} for point in result["indicators"])


def test_worker_persists_only_selected_outputs_and_reordered_requests_are_idempotent(
    client, store, rows
):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    path = f"/api/v1/sessions/{sess['id']}/analyses"
    body = {"indicators": [{**selection("MACD@2"), "outputs": ["histogram", "macd"]}]}
    response = client.post(path, json=body, headers={"Idempotency-Key": "chosen-outputs"})
    assert response.status_code == 202, response.text
    run = response.json()
    body["indicators"][0]["outputs"].reverse()
    assert (
        client.post(path, json=body, headers={"Idempotency-Key": "chosen-outputs"}).json()["id"]
        == run["id"]
    )
    body["indicators"][0]["outputs"] = ["signal"]
    assert (
        client.post(path, json=body, headers={"Idempotency-Key": "chosen-outputs"}).status_code
        == 409
    )
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed"
    assert set(final["series_metadata"]) == {"average__macd", "average__histogram"}
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators&limit=1000").json()[
        "items"
    ]
    assert len(points) == len(rows)
    assert all(set(point["values"]) == set(final["series_metadata"]) for point in points)
