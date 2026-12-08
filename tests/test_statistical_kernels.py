"""Frozen behavior before sharing Wilder, deviation, EMA difference and true range."""

import json
from decimal import Decimal as D, localcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from candlelab.domain.candles import Candle
from candlelab.domain.indicators.advanced_components import Klinger
from candlelab.domain.indicators.extended import TrueRange
from candlelab.domain.indicators.market_components import Chaikin
from candlelab.domain.indicators.oscillators import MACD
from candlelab.domain.indicators.extended import FirstMACD
from candlelab.domain.indicators.report_components import ContiguousWilder
from candlelab.domain.indicators.smoothing import Wilder
from candlelab.domain.indicators.statistics import PopulationDeviation
from candlelab.domain.indicators.volatility import Bands, Volatility
from test_shared_kernels import digest, values
from test_indicator_reuse import datasets, output_digest

FIXTURE = Path(__file__).parent / "fixtures/statistical_kernels_reference.json"


def specifications():
    return [
        dict(
            kind=kind,
            period=period,
            construction_precision=precision,
            update_precisions=schedule,
            sequence=sequence,
        )
        for kind in (
            "wilder",
            "contiguous",
            "deviation",
            "bands",
            "true_range",
            "volatility",
            "seeded_macd",
            "first_macd",
            "klinger",
            "chaikin",
        )
        for period in (1, 3, 7)
        for precision, schedule in ((9, [50]), (28, [50]), (50, [50]), (9, [9, 28, 50]))
        for sequence in ("bounded", "precise", "missing")
    ]


def create(spec):
    period = spec["period"]
    p = SimpleNamespace(fast=period, slow=period + 3, signal=period + 1)
    return {
        "wilder": lambda: (Wilder(period), False),
        "contiguous": lambda: (ContiguousWilder(period), False),
        "deviation": lambda: (PopulationDeviation(period), False),
        "bands": lambda: (Bands(period, "1.23456789"), False),
        "true_range": lambda: (TrueRange(period), True),
        "volatility": lambda: (Volatility(period), True),
        "seeded_macd": lambda: (MACD(p.fast, p.slow, p.signal), False),
        "first_macd": lambda: (FirstMACD(p), True),
        "klinger": lambda: (Klinger(p), True),
        "chaikin": lambda: (Chaikin(p), True),
    }[spec["kind"]]()


def output(spec):
    with localcontext() as context:
        context.prec = spec["construction_precision"]
        calculator, candle_input = create(spec)
        result = []
        for index, value in enumerate(values(spec["sequence"])):
            context.prec = spec["update_precisions"][index % len(spec["update_precisions"])]
            candle = Candle(
                index * 60000,
                value,
                None if value is None else value + 1,
                None if value is None else value - 1,
                value,
                D(index % 7),
                (index + 1) * 60000 - 1,
                D(0),
                0,
                D(0),
                D(0),
                "0",
            )
            try:
                result.append({"value": calculator.update(candle if candle_input else value)})
            except Exception as exc:
                result.append({"error": type(exc).__name__})
        return digest(result)


def graph_cases():
    result = []
    for identifier in (
        "ATR@2",
        "BOLLINGER@1",
        "DMI@1",
        "SMMA@1",
        "KLINGER@1",
        "CHAIKIN_OSCILLATOR@1",
    ):
        result.append((identifier, {}))
    result.extend(
        [
            ("ATR@2", {"period": 3}),
            ("BOLLINGER@1", {"period": 3, "deviations": "1.23456789"}),
            ("DMI@1", {"period": 3}),
            ("SMMA@1", {"period": 3}),
            ("KLINGER@1", {"fast": 2, "slow": 5, "signal": 3}),
            ("CHAIKIN_OSCILLATOR@1", {"fast": 2, "slow": 5}),
        ]
    )
    return result


@pytest.fixture(scope="module")
def reference():
    return json.loads(FIXTURE.read_text())


@pytest.mark.parametrize("index,spec", enumerate(specifications()))
def test_primitives_match_before_refactor(index, spec, reference):
    assert spec == reference["cases"][index]["spec"]
    assert output(spec) == reference["cases"][index]["sha256"]


@pytest.mark.parametrize("index,case", enumerate(graph_cases()))
@pytest.mark.parametrize("dataset", ["real", "boundaries"])
def test_published_graphs_match_before_refactor(index, case, dataset, reference):
    identifier, parameters = case
    assert (
        output_digest(identifier, parameters, datasets()[dataset])
        == reference["graphs"][dataset][index]
    )
