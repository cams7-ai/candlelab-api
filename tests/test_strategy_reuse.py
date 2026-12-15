"""Pre-unification contracts and full financial traces of every strategy."""

import json
import re
import math
from decimal import Decimal as D
from pathlib import Path

import pytest

from candlelab.config import Settings
from candlelab.domain.engine import simulate
from candlelab.domain.execution_profile import ExecutionProfile, simulate_profile
from candlelab.domain.run_policies import strategy_policy
from candlelab.domain.series import strategy_series
from candlelab.domain.strategies import catalog, resolve, strategy_spec
from test_indicator_reuse import datasets, digest
from test_tutorial import candles, auxiliary

FIXTURE = Path(__file__).parent / "fixtures/strategy_reuse_reference.json"


def data_sets():
    real = datasets()["real"]
    prices = [
        round(100 + 8 * math.sin(i / 6) + 3 * math.sin(i / 17) + i / 100, 8) for i in range(360)
    ]
    return {"real": real, "synthetic": candles(prices)}


def trace(identifier, parameters, data):
    definitions = json.loads(FIXTURE.read_text())["catalog"] if FIXTURE.exists() else catalog()
    definition = next(item for item in definitions if item["id"] == identifier)
    if definition["required_data"]:
        parameters = dict(parameters, auxiliary_json=json.dumps(auxiliary(data)))
    spec, parsed = resolve(identifier, parameters)
    execution = ExecutionProfile() if identifier == "ORDER_COMBINATION@1" else None
    result = (
        simulate_profile(data, identifier, parameters, D(1000), D(".001"), D(".000001"), execution)
        if execution
        else simulate(data, identifier, parameters, D(1000), D(".001"), D(".000001"))
    )
    policy = strategy_policy(
        identifier,
        spec,
        parsed,
        Settings().instrument("BTCUSDT", "1h"),
        has_auxiliary=bool(spec.required_data),
        execution=execution,
    )
    return {
        "result": digest(result),
        "series": digest(strategy_series(identifier, parsed.model_dump())),
        "policy": digest(policy),
    }


def specifications():
    result = [
        dict(identifier=row["id"], parameters={}, dataset=dataset)
        for row in catalog()
        for dataset in ("real", "synthetic")
    ]
    for identifier in ("TV_BOLLINGER_STOP@1", "TV_BOLLINGER_DIRECTED_STOP@1"):
        for period in (2, 7, 20):
            result.append(
                dict(
                    identifier=identifier,
                    parameters=dict(period=period, deviations="1.23456789", warmup_bars=0),
                    dataset="synthetic",
                )
            )
    for identifier in ("TV_CHANNEL_BREAKOUT@1", "TV_PRICE_CHANNEL@1"):
        for lookback in (1, 5, 20):
            for tick in ("0", "0.01"):
                result.append(
                    dict(
                        identifier=identifier,
                        parameters=dict(lookback=lookback, tick=tick, warmup_bars=0),
                        dataset="synthetic",
                    )
                )
    return result


@pytest.fixture(scope="module")
def reference():
    return json.loads(FIXTURE.read_text())


@pytest.fixture(scope="module")
def data():
    return data_sets()


@pytest.mark.parametrize("index", range(146))
def test_full_financial_trace_preserved(index, reference, data):
    row = reference["cases"][index]
    spec = row["spec"]
    assert trace(spec["identifier"], spec["parameters"], data[spec["dataset"]]) == row["trace"]


def published_descriptor(original):
    # The only intentional descriptor change is the requested display-name suffix.
    return {**original, "name": re.sub(r"(?: · relatório \d+| — corrigida \(v2\))$", "", original["name"])}


def test_legacy_contracts_and_catalog_are_preserved(reference):
    from candlelab.domain.strategies import REGISTRY, strategy_definition
    from candlelab.domain.strategy_aliases import ALIASES

    assert len(catalog()) == 56
    assert len(ALIASES) == 8
    assert not set(REGISTRY) & set(ALIASES)
    assert {item["id"] for item in catalog()} | set(ALIASES) == {
        row["id"] for row in reference["catalog"]
    }
    for old in reference["catalog"]:
        assert strategy_definition(old["id"]) == published_descriptor(old)


@pytest.mark.parametrize("identifier", ["TV_BOLLINGER_DIRECTED_STOP@1", "TV_PRICE_CHANNEL@1"])
def test_alias_and_canonical_have_identical_financial_results(identifier, data):
    from candlelab.domain.strategy_aliases import canonical_parameters

    target, parameters = canonical_parameters(identifier, {})
    old = simulate(data["real"], identifier, {}, D(1000), D(".001"), D(".000001"))
    canonical = simulate(data["real"], target, parameters, D(1000), D(".001"), D(".000001"))

    def financial(value):
        if isinstance(value, dict):
            return {key: financial(item) for key, item in value.items() if key != "reason"}
        if isinstance(value, list):
            return [financial(item) for item in value]
        return value

    assert financial(old) == financial(canonical)


@pytest.mark.parametrize("direction", [-1, 0, 2, True, 1.0, "1"])
def test_alias_keeps_strict_historical_validation(direction):
    from candlelab.domain.errors import AppError

    with pytest.raises(AppError):
        resolve("TV_BOLLINGER_DIRECTED_STOP@1", {"direction": direction})


def test_strategy_http_contract_and_alias_descriptions(client, reference):
    body = client.get("/api/v1/strategies").json()
    assert body["contract_version"] == "STRATEGIES@2"
    assert len(body["items"]) == 56
    from candlelab.domain.strategy_aliases import ALIASES

    assert body["aliases"] == {key: alias.target for key, alias in ALIASES.items()}
    for old in reference["catalog"]:
        response = client.get("/api/v1/strategies/" + old["id"])
        assert response.status_code == 200
        assert response.json() == published_descriptor(old)
    assert client.get("/api/v1/strategies/UNKNOWN@1").status_code == 422


@pytest.mark.parametrize(
    "identifier",
    [
        "TV_BOLLINGER_DIRECTED_STOP@1",
        "TV_PRICE_CHANNEL@1",
        "BOLLINGER_RECOVERY@1",
        "MEAN_REVERSION@1",
        "RSI_BOLLINGER@1",
        "RANKING_CONFIRMATION@1",
        "MOMENTUM_RANKING@1",
        "TV_TECHNICAL_RATINGS@1",
    ],
)
def test_saved_alias_configuration_and_worker_preserve_original_contract(
    client, store, rows, identifier
):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    parameters = {"warmup_bars": 0} if identifier.startswith("TV_") else {}
    if "RANKING" in identifier:
        parameters["auxiliary_json"] = json.dumps(
            auxiliary(candles([float(row[4]) for row in rows]))
        )
        # Match the upload timestamps rather than the independent synthetic fixture.
        observations = json.loads(parameters["auxiliary_json"])
        for observation, row in zip(observations, rows):
            observation["open_time_ms"] = row[0]
        parameters["auxiliary_json"] = json.dumps(observations)
    created = client.post(
        "/api/v1/strategy-combinations",
        json=dict(
            name="Historical " + identifier,
            kind="preset" if strategy_spec(identifier).category == "combination" else "strategy",
            strategy_id=identifier,
            parameters=parameters,
        ),
    )
    assert created.status_code == 201, created.text
    definition = created.json()
    assert definition["strategy_id"] == identifier
    path = f"/api/v1/sessions/{sess['id']}/runs"
    request = dict(combination_id=definition["id"])
    response = client.post(path, json=request, headers={"Idempotency-Key": "legacy-alias"})
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["strategy_id"] == identifier
    assert (
        client.post(path, json=request, headers={"Idempotency-Key": "legacy-alias"}).json()["id"]
        == run["id"]
    )
    assert Worker(store).once()
    saved = store.run(run["id"])
    assert saved["status"] == "completed"
    assert saved["strategy_id"] == identifier
    assert saved["combination_snapshot"]["strategy_id"] == identifier


@pytest.mark.parametrize(
    "identifier",
    [
        "BOLLINGER_RECOVERY@1",
        "MEAN_REVERSION@1",
        "RSI_BOLLINGER@1",
        "RANKING_CONFIRMATION@1",
        "MOMENTUM_RANKING@1",
        "TV_TECHNICAL_RATINGS@1",
    ],
)
def test_historical_policy_alias_is_not_a_silent_rule_upgrade(identifier):
    from candlelab.domain.strategy_aliases import canonical_parameters

    with pytest.raises(ValueError, match="regras diferentes"):
        canonical_parameters(identifier, {})


def test_catalog_contains_one_public_contract_per_strategy_family():
    from candlelab.domain.strategy_aliases import ALIASES

    families = [item["id"].split("@")[0] for item in catalog()]
    assert len(families) == len(set(families))
    assert all(alias.target in {item["id"] for item in catalog()} for alias in ALIASES.values())
