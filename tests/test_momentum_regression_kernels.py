"""Exact references captured before sharing RSI, ROC and regression formulas."""

import json
from decimal import Decimal as D, localcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from candlelab.domain.candles import Candle
from candlelab.domain.indicators.context_components import RegressionChannel
from candlelab.domain.indicators.oscillators import RSI
from candlelab.domain.indicators.oscillator_components import ROCSeries, SeriesRSI, LinearWindow
from candlelab.domain.indicators.runtime import PriorWindow
from test_shared_kernels import digest, values
from test_indicator_reuse import datasets, output_digest

FIXTURE = Path(__file__).parent / "fixtures/momentum_regression_reference.json"


def specifications():
    return [
        dict(
            kind=kind,
            period=period,
            construction_precision=precision,
            update_precisions=schedule,
            sequence=sequence,
        )
        for kind in ("rsi", "series_rsi", "roc", "prior_roc", "linear", "correlation", "channel")
        for period in (1, 3, 6, 31)
        for precision, schedule in ((2, [50]), (9, [50]), (28, [50]), (50, [50]), (9, [9, 28, 50]))
        for sequence in ("bounded", "precise", "missing", "flat", "reversals")
    ]


def create(spec):
    period = spec["period"]
    return {
        "rsi": lambda: (RSI(period), False),
        "series_rsi": lambda: (SeriesRSI(period), False),
        "roc": lambda: (ROCSeries(period), False),
        "prior_roc": lambda: (PriorWindow(period, "roc"), True),
        "linear": lambda: (LinearWindow(period), True),
        "correlation": lambda: (LinearWindow(period, True), True),
        "channel": lambda: (
            RegressionChannel(SimpleNamespace(period=period, multiplier="1.23456789")),
            True,
        ),
    }[spec["kind"]]()


def output(spec):
    with localcontext() as context:
        context.prec = spec["construction_precision"]
        calculator, candle_input = create(spec)
        data = values("bounded" if spec["sequence"] in {"flat", "reversals"} else spec["sequence"])
        if spec["sequence"] == "flat":
            data = [D("123.456789012345")] * 80
        elif spec["sequence"] == "reversals":
            data = [D(100 + (index % 13 - 6) * (1 if index % 2 else -1)) for index in range(80)]
        result = []
        for index, value in enumerate(data):
            context.prec = spec["update_precisions"][index % len(spec["update_precisions"])]
            candle = Candle(
                index * 60000,
                value,
                value,
                value,
                value,
                D(1),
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
    identifiers = (
        "RSI@1",
        "ROC@1",
        "CONNORS_RSI@1",
        "LSMA@1",
        "TREND_STRENGTH@1",
        "ROLLING_REGRESSION_CHANNEL@1",
        "COPPOCK@1",
        "KST@1",
    )
    result = [(identifier, {}) for identifier in identifiers]
    result += [
        (identifier, {"period": 6})
        for identifier in (
            "RSI@1",
            "ROC@1",
            "LSMA@1",
            "TREND_STRENGTH@1",
            "ROLLING_REGRESSION_CHANNEL@1",
        )
    ]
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
def test_graphs_match_before_refactor(index, case, dataset, reference):
    identifier, parameters = case
    assert (
        output_digest(identifier, parameters, datasets()[dataset])
        == reference["graphs"][dataset][index]
    )
