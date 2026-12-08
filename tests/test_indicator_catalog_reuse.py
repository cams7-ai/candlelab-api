"""Whole-catalog output hashes frozen before the final reuse audit."""

import json
from dataclasses import replace
from decimal import localcontext
from pathlib import Path

import pytest

from candlelab.domain.indicators.aliases import ALIASES
from candlelab.domain.indicators.runtime import REGISTRY, IndicatorGraph, indicator_definition
from test_indicator_reuse import datasets, digest

FIXTURE = Path(__file__).parent / "fixtures/indicator_catalog_reuse_reference.json"


def cases():
    return [
        (identifier, dataset, precision)
        for identifier in sorted(set(REGISTRY) | set(ALIASES))
        for dataset in ("real", "boundaries")
        for precision in (9, 28, 50)
    ]


@pytest.fixture(scope="module")
def data():
    return datasets()


def output(identifier, candles, precision):
    definition = indicator_definition(identifier)
    parameters = {}
    if "comparison_json" in definition["defaults"]:
        parameters["comparison_json"] = json.dumps(
            [
                dict(open_time_ms=c.open_time_ms, close_time_ms=c.close_time_ms, close=str(c.close))
                for c in candles
            ]
        )
    if identifier.startswith("BREADTH_"):
        parameters["universe_json"] = '["BTCUSDT","ETHUSDT"]'
        parameters["snapshot_json"] = json.dumps(
            [
                dict(
                    open_time_ms=c.open_time_ms,
                    close_time_ms=c.close_time_ms,
                    assets={
                        "BTCUSDT": dict(close=str(c.close), quote_volume="10"),
                        "ETHUSDT": dict(close=str(100 + i % 7), quote_volume="20"),
                    },
                )
                for i, c in enumerate(candles)
            ]
        )
    if definition.get("required_interval") == "1m":
        start = candles[0].open_time_ms // 86400000 * 86400000
        candles = [
            replace(c, open_time_ms=start + i * 60000, close_time_ms=start + (i + 1) * 60000 - 1)
            for i, c in enumerate(candles)
        ]
    result, errors = [], 0
    with localcontext() as context:
        context.prec = precision
        try:
            reader = IndicatorGraph().prepare(identifier, parameters)
        except Exception as exc:
            return dict(sha256=digest([type(exc).__name__]), errors=1, points=0)
        for candle in candles:
            try:
                result.append(reader(candle))
            except Exception as exc:
                result.append(dict(error=type(exc).__name__, code=getattr(exc, "code", None)))
                errors += 1
    return dict(sha256=digest(result), errors=errors, points=len(result))


@pytest.fixture(scope="module")
def reference():
    return json.loads(FIXTURE.read_text())


@pytest.mark.parametrize("index,case", enumerate(cases()))
def test_complete_catalog_preserves_outputs(index, case, data, reference):
    identifier, dataset, precision = case
    assert list(case) == reference["cases"][index]["case"]
    assert output(identifier, data[dataset], precision) == reference["cases"][index]["result"]
