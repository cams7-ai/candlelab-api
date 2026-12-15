"""Versioned entry fixes preserve @1 and enforce the corrected @2 boundaries."""

import json
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from candlelab.domain.components import RuleContext, bollinger_recovery
from candlelab.domain.strategies import REGISTRY, catalog, resolve
from candlelab.worker import Worker
from conftest import session, upload
from test_tutorial import auxiliary, candles, run


@pytest.mark.parametrize("top_n", [1, 3, 10])
@pytest.mark.parametrize(
    "liquidity,allowed", [("999999", False), ("1000000", True), ("2000000", True)]
)
def test_ranking_requires_actual_membership_in_liquid_universe(top_n, liquidity, allowed):
    data = candles([100])
    rows = auxiliary(data)
    rows[0]["universe"]["BTCUSDT"]["liquidity"] = liquidity
    spec, p = resolve(
        "RANKING_CONFIRMATION@2", {"top_n": top_n, "auxiliary_json": json.dumps(rows)}
    )
    result = spec.factory(p).on_close(data[0])
    assert result.buy_allowed is allowed
    assert result.values["rank"] == (D(1) if allowed else None)


def test_historical_ranking_is_retained_but_corrected_recipe_does_not_buy_illiquid_btc():
    prices = [100] * 40 + list(range(101, 121))
    data = candles(prices, [10] * 40 + [30] * 20)
    rows = auxiliary(data)
    for row in rows:
        row["universe"]["BTCUSDT"]["liquidity"] = "10"
    old = run("MOMENTUM_RANKING@1", data, rows=rows)
    corrected = run("MOMENTUM_RANKING@2", data, rows=rows)
    assert old["summary"]["buy_fills"] > 0
    assert corrected["summary"]["buy_fills"] == 0
    assert all(p["values"]["rank"] is None for p in corrected["indicators"])


@pytest.mark.parametrize(
    "close,expected", [(89, False), (90, True), (100, True), (110, True), (111, False)]
)
def test_bollinger_corrected_recovery_is_inside_both_bounds(close, expected):
    f = RuleContext(
        {
            "rule_version": 2,
            "mean": D(100),
            "lower": D(90),
            "upper": D(110),
            "old": {"lower": D(90)},
            "previous_c": SimpleNamespace(close=D(80)),
            "c": SimpleNamespace(close=D(close)),
        }
    )
    bollinger_recovery(f)
    assert f.buy is expected


@pytest.mark.parametrize("kind", ["BOLLINGER_RECOVERY", "MEAN_REVERSION", "RSI_BOLLINGER"])
def test_actual_strategies_block_overshoot_and_still_accept_recovery(kind):
    parameters = {"period": 5, "deviations": "1"}
    if kind == "MEAN_REVERSION":
        parameters["adx_limit"] = "100"
    if kind == "RSI_BOLLINGER":
        parameters.update(rsi_period=2, recovery="20")
    overshoot = candles([100] * 40 + [80, 130, 131])
    old = run(kind + "@1", overshoot, parameters)
    corrected = run(kind + "@2", overshoot, parameters)
    assert old["summary"]["buy_fills"] > 0
    assert corrected["summary"]["buy_fills"] == 0
    normal = run(kind + "@2", candles([100] * 40 + [80, 95, 100]), parameters)
    assert normal["summary"]["buy_fills"] > 0


def test_corrected_bollinger_recipe_and_free_composition_have_financial_parity():
    params = {"period": 5, "deviations": "1", "rsi_period": 2, "recovery": "20"}
    data = candles([100] * 40 + [80, 130, 100, 80, 95, 100] * 4)
    members = []
    for member in REGISTRY["RSI_BOLLINGER@2"].components:
        fields = REGISTRY[member["strategy_id"]].parameters.model_fields
        members.append(
            {
                "strategy_id": member["strategy_id"],
                "parameters": {k: v for k, v in params.items() if k in fields},
            }
        )
    published = run("RSI_BOLLINGER@2", data, params)
    composed = run(
        "CUSTOM_COMBINATION@1",
        data,
        {
            "definition_json": json.dumps(
                {"name": "Corrected", "kind": "custom", "members": members}
            )
        },
    )
    assert published["equity"] == composed["equity"]
    assert published["summary"] == composed["summary"]


def test_catalog_labels_historical_rules_and_corrected_components():
    items = {i["id"]: i for i in catalog()}
    assert len(items) == 56
    for kind in [
        "BOLLINGER_RECOVERY",
        "MEAN_REVERSION",
        "RSI_BOLLINGER",
        "RANKING_CONFIRMATION",
        "MOMENTUM_RANKING",
    ]:
        from candlelab.domain.strategies import strategy_definition

        assert kind + "@1" not in items
        assert "Versão histórica" in strategy_definition(kind + "@1")["limitations"]
        assert items[kind + "@2"]["name"] == strategy_definition(kind + "@1")["name"]
        assert " — corrigida" not in items[kind + "@2"]["name"]
    assert items["RANKING_CONFIRMATION@2"]["combinable"]
    assert not items["MOMENTUM_RANKING@2"]["combinable"]
    assert items["RSI_BOLLINGER@2"]["components"][0]["strategy_id"] == "BOLLINGER_RECOVERY@2"
    assert items["MOMENTUM_RANKING@2"]["components"][1]["strategy_id"] == "RANKING_CONFIRMATION@2"


@pytest.mark.parametrize("kind", ["RANKING_CONFIRMATION@2", "MOMENTUM_RANKING@2"])
def test_corrected_auxiliary_versions_require_btc_dataset(client, rows, kind):
    dataset = upload(client, rows, symbol="ETHUSDT").json()
    sess = session(client, dataset["id"]).json()
    observations = [
        {
            "open_time_ms": r[0],
            "universe": {
                "BTCUSDT": {"roc": "5", "liquidity": "10"},
                "ETHUSDT": {"roc": "2", "liquidity": "2000000"},
            },
        }
        for r in rows
    ]
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/runs",
        json={"strategy_id": kind, "parameters": {"auxiliary_json": json.dumps(observations)}},
    )
    assert response.status_code == 422


def test_corrected_run_keeps_version_and_metadata_through_worker(client, store, rows):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/runs", json={"strategy_id": "MEAN_REVERSION@2"}
    )
    assert response.status_code == 202
    created = response.json()
    assert "bollinger_upper" in created["series_metadata"]
    assert Worker(store).once()
    completed = client.get("/api/v1/runs/" + created["id"]).json()
    assert completed["status"] == "completed"
    assert completed["strategy_id"] == "MEAN_REVERSION@2"
    assert completed["parameters"] == created["parameters"]
    assert completed["series_metadata"] == created["series_metadata"]
