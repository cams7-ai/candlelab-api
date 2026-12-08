"""Aliases preserve historical inputs without independent registrations."""

from dataclasses import replace

import pytest

from candlelab.domain.errors import AppError
from candlelab.domain.indicators.aliases import ALIASES
from candlelab.domain.indicators.runtime import (
    REGISTRY,
    IndicatorGraph,
    indicator_catalog,
    indicator_definition,
    resolve_indicator,
)
from test_indicator_reuse import datasets


def test_aliases_are_not_registered_or_listed():
    assert len(ALIASES) == 16
    assert len(REGISTRY) == 126
    assert not set(ALIASES) & set(REGISTRY)
    assert {item["id"] for item in indicator_catalog()} == set(REGISTRY)
    assert all(alias.target in REGISTRY for alias in ALIASES.values())


@pytest.mark.parametrize("identifier", ALIASES)
def test_alias_factory_projects_only_original_outputs(identifier):
    definition = indicator_definition(identifier)
    spec, parsed = resolve_indicator(identifier)
    assert list(spec.outputs) == definition["outputs"]
    assert parsed.model_dump() == definition["defaults"]


@pytest.mark.parametrize(
    "identifier,parameters",
    [
        ("EMA@1", {"initialization": "first_close"}),
        ("EMA@2", {"period": True}),
        ("MACD@1", {"fast": 3}),
        ("DONCHIAN@1", {"window": "including_current"}),
        ("PIVOTS_STANDARD@1", {"method": "fibonacci"}),
        ("TECHNICAL_RATINGS_MA@1", {"group": "all"}),
        ("RETURN_CORRELATION@1", {"mode": "prices"}),
        ("VWAP@1", {"anchor": "dataset"}),
    ],
)
def test_alias_validation_does_not_admit_new_contract_options(identifier, parameters):
    with pytest.raises(AppError):
        resolve_indicator(identifier, parameters)


@pytest.mark.parametrize("identifier", ["VWAP@1", "ANCHORED_VWAP@1"])
def test_old_unchecked_clocks_are_preserved(identifier):
    first, second = datasets()["boundaries"][:2]
    second = replace(
        second,
        open_time_ms=second.open_time_ms + 3600000,
        close_time_ms=second.close_time_ms + 3600000,
    )
    read = IndicatorGraph().prepare(identifier, {})
    read(first)
    assert read(second)["value"] is None  # Both original bars have zero volume.
    canonical = IndicatorGraph().prepare("ANCHORED_VWAP@3", {})
    canonical(first)
    with pytest.raises(AppError):
        canonical(second)


def test_http_catalog_exposes_only_targets_and_describes_alias_on_demand(client):
    response = client.get("/api/v1/indicators")
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 126
    assert body["contract_version"] == "INDICATORS@2"
    assert body["aliases"] == {key: alias.target for key, alias in ALIASES.items()}
    for identifier in ALIASES:
        result = client.get("/api/v1/indicators/" + identifier)
        assert result.status_code == 200
        assert result.json()["id"] == identifier
        assert result.json()["defaults"] == indicator_definition(identifier)["defaults"]
    assert client.get("/api/v1/indicators/UNKNOWN@1").status_code == 422
