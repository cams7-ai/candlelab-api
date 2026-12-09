"""0.4 contracts: shared causal state, complete metadata and legacy parity."""

import json
from decimal import Decimal as D

import pytest

from candlelab.domain.errors import AppError
from candlelab.domain.indicators.runtime import IndicatorGraph, bind_indicators, indicator_catalog
from candlelab.domain.orders import OrderIntent, purchase_quantity
from candlelab.domain.series import strategy_series
from candlelab.domain.strategies import strategy_spec, REGISTRY, resolve
from test_tutorial import candles, run


def test_identical_requests_update_once_and_runs_are_isolated():
    data = candles([10, 20, 30, 40])
    graph = IndicatorGraph()
    for c in data:
        first = graph.read("EMA@1", {"period": 3}, c)
        assert graph.read("EMA@1", {"period": 3}, c) == first
    assert graph.update_count == 4
    assert len(graph.nodes) == 1
    assert first["value"] == 30
    independent = IndicatorGraph()
    assert independent.read("EMA@1", {"period": 3}, data[-1])["value"] is None
    assert graph.read("EMA@1", {"period": 3}, data[-1])["value"] == 30


def test_graph_rejects_reversed_conflicting_and_late_dependencies():
    from dataclasses import replace

    data = candles([10, 20])
    graph = IndicatorGraph()
    graph.read("SMA@1", {"period": 2}, data[0])
    graph.read("SMA@1", {"period": 2}, data[1])
    with pytest.raises(AppError, match="temporal"):
        graph.read("SMA@1", {"period": 2}, data[0])
    with pytest.raises(AppError, match="conflitante"):
        graph.read("SMA@1", {"period": 2}, replace(data[1], close=D(21)))
    with pytest.raises(AppError, match="primeiro candle"):
        graph.read("RSI@1", {}, data[1])


def test_nested_composition_shares_dependencies_without_sharing_portfolio():
    definition = {
        "name": "EMA with direction",
        "kind": "custom",
        "members": [
            {"strategy_id": "EMA_CROSS@1", "parameters": {"short_window": 8, "long_window": 21}},
            {"strategy_id": "EMA_DIRECTION@1"},
        ],
    }
    definition = {
        "name": "Nested sharing",
        "kind": "custom",
        "members": [
            {"combination": definition},
            {"strategy_id": "EMA_CROSS@1", "parameters": {"short_window": 8, "long_window": 21}},
        ],
    }
    spec, p = resolve("CUSTOM_COMBINATION@1", {"definition_json": json.dumps(definition)})
    strategy = spec.factory(p)
    graph = bind_indicators(strategy)
    data = candles(list(range(10, 45)))
    for c in data:
        evaluation = strategy.on_close(c)
    assert len(graph.nodes) == 2
    assert graph.update_count == len(data) * 2
    leaves = [*strategy.strategies[0].strategies, strategy.strategies[1]]
    assert all(s.indicator_graph is graph for s in leaves)
    metadata = strategy_series("CUSTOM_COMBINATION@1", p.model_dump())
    assert "member_1__member_2__ema_short" in metadata
    assert set(evaluation.values) <= metadata.keys()


@pytest.mark.parametrize("strategy_id", [key for key in REGISTRY if key != "CUSTOM_COMBINATION@1"])
def test_every_published_value_has_explicit_metadata(strategy_id):
    data = candles([100] * 40 + [80, 85, 95, 110, 115, 100] * 8)
    spec = strategy_spec(strategy_id)
    parameters = spec.parameters().model_dump()
    if spec.required_data:
        from test_tutorial import auxiliary

        parameters["auxiliary_json"] = json.dumps(auxiliary(data))
    metadata = strategy_series(strategy_id, parameters)
    output = run(strategy_id, data, parameters)
    keys = {k for point in output["indicators"] for k in point["values"]}
    assert keys <= metadata.keys()


def test_catalog_and_unknown_indicator_validation():
    items = indicator_catalog()
    assert len(items) == 126
    assert {i["initialization"] for i in items} >= {
        "EXPLICIT_FIRST_CLOSE_OR_SMA_SEED",
        "EXPLICIT_INCLUDE_OR_EXCLUDE_CURRENT_CANDLE",
    }
    graph = IndicatorGraph()
    c = candles([10])[0]
    with pytest.raises(AppError):
        graph.read("SMA@999", {}, c)
    with pytest.raises(AppError):
        graph.read("SMA@1", {"period": True}, c)
    with pytest.raises(AppError):
        graph.read("SMA@1", {"source": "high"}, c)


def test_execution_intents_keep_limit_gap_sizing_and_reject_unsupported_orders():
    c = candles([100])[0]
    assert OrderIntent.parse({"limit_price": "99.5"}).reference_price(c, "BUY") == D("99.5")
    assert OrderIntent.parse({"limit_price": "98"}).reference_price(c, "BUY") is None
    assert OrderIntent.parse({"limit_price": "101"}).reference_price(c, "BUY") == c.open
    assert purchase_quantity(D(1000), D(1000), D(100), D(".001"), D(".000001")) == D("9.990009")
    with pytest.raises(AppError):
        OrderIntent.parse({"stop_price": "110"})
    with pytest.raises(AppError):
        OrderIntent.parse({"maker": True})
    with pytest.raises(AppError):
        OrderIntent.parse({"installments": True})


def test_indicator_catalog_http_and_run_snapshot(client, rows):
    from conftest import upload, session

    response = client.get("/api/v1/indicators")
    assert response.status_code == 200
    assert response.json()["contract_version"] == "INDICATORS@2"
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    created = client.post(
        f"/api/v1/sessions/{sess['id']}/runs", json={"strategy_id": "RSI_REVERSION@1"}
    )
    assert created.status_code == 202
    metadata = created.json()["series_metadata"]["rsi"]
    assert metadata["pane"] == "rsi" and metadata["bounds"] == [0, 100]
    assert (
        client.get("/api/v1/runs/" + created.json()["id"]).json()["series_metadata"]["rsi"]
        == metadata
    )


@pytest.mark.parametrize("parameters", [[], False, 0, "", ()])
def test_indicator_parameters_reject_non_objects_even_when_empty(parameters):
    graph = IndicatorGraph()
    with pytest.raises(AppError):
        graph.read("SMA@1", parameters, candles([10])[0])
    assert graph.last_time is None
    assert graph.nodes == {} and graph.cache == {} and graph.update_count == 0


@pytest.mark.parametrize(
    "indicator_id, parameters",
    [("SMA@999", {}), ("SMA@1", {"period": True}), ("RSI@1", {})],
)
def test_rejected_indicator_request_does_not_advance_existing_graph(indicator_id, parameters):
    data = candles([10, 20, 30])
    graph = IndicatorGraph()
    first = graph.read("SMA@1", {"period": 2}, data[0])
    cache = dict(graph.cache)
    with pytest.raises(AppError):
        graph.read(indicator_id, parameters, data[2])
    assert graph.last_time == data[0].open_time_ms
    assert graph.candle == data[0]
    assert graph.cache == cache and graph.update_count == 1
    assert graph.read("SMA@1", {"period": 2}, data[0]) == first
    assert graph.read("SMA@1", {"period": 2}, data[1])["value"] == D(15)
    assert graph.read("SMA@1", {"period": 2}, data[2])["value"] == D(25)


def test_invalid_first_request_does_not_select_graph_start_time():
    data = candles([10, 20])
    graph = IndicatorGraph()
    with pytest.raises(AppError):
        graph.read("SMA@999", {}, data[1])
    assert graph.read("SMA@1", {"period": 1}, data[0])["value"] == D(10)


def test_omitted_indicator_parameters_still_use_defaults():
    from candlelab.domain.indicators.runtime import resolve_indicator

    assert resolve_indicator("SMA@1")[1].period == 20
    assert resolve_indicator("SMA@1", {})[1].period == 20
