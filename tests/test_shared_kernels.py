"""Frozen primitive behavior across seed, precision, null and window policies."""

import hashlib
import json
from decimal import Decimal as D, localcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from candlelab.domain.candles import Candle
from candlelab.domain.indicators.aliases import ALIASES
from candlelab.domain.indicators.configurable_variants import (
    ConfigurableEMA,
    ConfigurableMACD,
    ConfigurableDonchian,
)
from candlelab.domain.indicators.extended import FirstEMA, FirstMACD, Rolling, Channel
from candlelab.domain.indicators.oscillators import MACD
from candlelab.domain.indicators.runtime import PriorWindow, indicator_catalog, indicator_definition
from candlelab.domain.indicators.smoothing import MovingAverage

FIXTURE = Path(__file__).parent / "fixtures/shared_kernels_reference.json"


def specifications():
    variants = [
        dict(kind=kind, period=period)
        for period in (1, 3, 7)
        for kind in ("sma", "seeded_ema", "first_ema", "mean", "sum", "min", "max", "wma")
    ]
    variants += [
        dict(kind=kind, period=3)
        for kind in (
            "macd",
            "first_macd",
            "configured_macd_sma",
            "configured_macd_first",
            "configured_ema_sma",
            "configured_ema_first",
            "channel",
            "prior_channel",
            "configured_channel_current",
            "configured_channel_previous",
            "prior_volume",
            "roc",
            "unknown_prior",
        )
    ]
    return [
        dict(
            variant=variant,
            construction_precision=precision,
            update_precisions=schedule,
            sequence=sequence,
        )
        for variant in variants
        for precision, schedule in ((9, [50]), (28, [50]), (50, [50]), (9, [9, 28, 50]))
        for sequence in ("bounded", "precise", "missing")
    ]


def values(sequence):
    raw = ["999999999999.999999999999", "0.000000000001", "12.345678901234", "100.000000000001"]
    if sequence == "precise":
        raw = [
            "1.000000000000000000000000000000000000000000000001",
            "999999999999.999999999999",
            "0.000000000000000000000000000000000000000000000001",
            "0",
        ]
    result = [D(raw[i % len(raw)]) for i in range(80)]
    if sequence == "missing":
        for index in (0, 2, 9, 34):
            result[index] = None
    return result


def digest(value):
    return hashlib.sha256(
        json.dumps(value, default=str, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def create(variant):
    kind, period = variant["kind"], variant["period"]
    if kind == "sma":
        return MovingAverage(period), False
    if kind == "seeded_ema":
        return MovingAverage(period, True), False
    if kind == "first_ema":
        return FirstEMA(period), False
    if kind in {"mean", "sum", "min", "max", "wma"}:
        return Rolling(period, kind), False
    p = SimpleNamespace(period=period, fast=2, slow=4, signal=3)
    if kind == "macd":
        return MACD(p.fast, p.slow, p.signal), False
    if kind == "first_macd":
        return FirstMACD(p), True
    if kind.startswith("configured_macd"):
        p.initialization = "sma_seed" if kind.endswith("sma") else "first_close"
        return ConfigurableMACD(p), True
    if kind.startswith("configured_ema"):
        p.initialization = "sma_seed" if kind.endswith("sma") else "first_close"
        return ConfigurableEMA(p), True
    if kind == "channel":
        return Channel(period), True
    if kind.startswith("configured_channel"):
        p.window = "including_current" if kind.endswith("current") else "previous_candles"
        return ConfigurableDonchian(p), True
    return PriorWindow(
        period,
        {
            "prior_channel": "channel",
            "prior_volume": "volume",
            "roc": "roc",
            "unknown_prior": "unknown",
        }[kind],
    ), True


def output(spec):
    with localcontext() as context:
        context.prec = spec["construction_precision"]
        calculator, candle_input = create(spec["variant"])
        result = []
        for index, value in enumerate(values(spec["sequence"])):
            context.prec = spec["update_precisions"][index % len(spec["update_precisions"])]
            candle = Candle(
                index * 60000,
                value,
                None if value is None else value + 1,
                None if value is None else value - 1,
                value,
                value,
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


@pytest.fixture(scope="module")
def reference():
    return json.loads(FIXTURE.read_text())


@pytest.mark.parametrize("index,spec", enumerate(specifications()))
def test_primitive_behavior_is_unchanged(index, spec, reference):
    assert spec == reference["cases"][index]["spec"]
    assert output(spec) == reference["cases"][index]["sha256"]


def test_catalog_and_alias_descriptions_are_unchanged(reference):
    assert digest(indicator_catalog()) == reference["catalog"]
    assert digest([indicator_definition(key) for key in ALIASES]) == reference["aliases"]
