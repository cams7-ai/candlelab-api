"""Exact pre-refactor outputs and public contracts, including legacy adapters."""

import gzip
import hashlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest

from candlelab.domain.candles import parse_candles
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.runtime import IndicatorGraph, indicator_catalog


FIXTURES = Path(__file__).parent / "fixtures"


def cases():
    result = [
        ("MA_RIBBON@1", {}),
        ("ANCHORED_VWAP@1", {}),
        ("DAILY_TWAP@1", {}),
        ("PIVOTS_STANDARD@1", {}),
        ("VWAP_PERIODIC@1", {"days": 2}),
    ]
    for kind in ("sma", "ema", "wma", "smma", "vwma"):
        result.append(("MA_RIBBON@2", dict(average_type=kind)))
    for method in ("traditional", "fibonacci", "woodie", "classic", "dm", "camarilla"):
        for period in ("day", "week", "month", "quarter", "year"):
            result.append(("PIVOTS_STANDARD@2", dict(method=method, period=period)))
    for identifier in ("ANCHORED_VWAP@2", "TWAP@2"):
        for anchor in ("dataset", "day", "week", "month", "quarter", "year", "new_high", "new_low"):
            for source in ("close", "hl2", "hlc3", "ohlc4"):
                result.append((identifier, dict(anchor=anchor, source=source)))
        result.append(
            (identifier, dict(anchor="dataset", anchor_time_ms=1795482000000, deviations="0"))
        )
    return result


def datasets():
    reference = json.loads(
        gzip.decompress((FIXTURES / "report_correlation_reference.json.gz").read_bytes())
    )
    real = parse_candles(reference["candles"], "1h", 2000)
    start = int(datetime(2025, 12, 30, 12, tzinfo=timezone.utc).timestamp() * 1000)
    rows = []
    for i in range(120):
        # Twelve decimal places, tiny and large weights, zero-volume prefixes,
        # reversals, partial first days and a year/quarter boundary.
        close = D("999999999000.000000000001") + (i % 11 - 5)
        volume = "0" if i < 3 or i % 9 == 0 else "0.000000000001" if i % 2 else "999999999999"
        stamp = start + i * 3600000
        rows.append(
            [
                stamp,
                str(close - D(".25")),
                str(close + 1),
                str(close - 1),
                str(close),
                volume,
                stamp + 3599999,
                "100",
                1,
                "0",
                "0",
                "0",
            ]
        )
    return {"real": real, "boundaries": parse_candles(rows, "1h", 2000)}


def digest(value):
    return hashlib.sha256(
        json.dumps(value, default=str, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def output_digest(identifier, parameters, data):
    reader = IndicatorGraph().prepare(identifier, parameters)
    return digest([reader(candle) for candle in data])


@pytest.fixture(scope="module")
def reference():
    return json.loads((FIXTURES / "indicator_reuse_reference.json").read_text())


@pytest.fixture(scope="module")
def data():
    return datasets()


@pytest.mark.parametrize("index,case", enumerate(cases()))
def test_exact_pre_refactor_outputs(index, case, reference, data):
    identifier, parameters = case
    expected = reference["cases"][index]
    assert [identifier, parameters] == expected["request"]
    for name, candles in data.items():
        assert output_digest(identifier, parameters, candles) == expected["outputs"][name]


def test_public_catalog_keeps_non_alias_contracts_unchanged():
    from candlelab.domain.indicators.aliases import ALIASES

    historical = json.loads((FIXTURES / "configurable_legacy_reference.json").read_text())[
        "catalog"
    ]
    assert [item for item in indicator_catalog() if not item["id"].endswith("@3")] == [
        item for item in historical if item["id"] not in ALIASES
    ]


@pytest.mark.parametrize(
    "identifier",
    [
        "PIVOTS_STANDARD@1",
        "PIVOTS_STANDARD@2",
        "DAILY_TWAP@1",
        "TWAP@2",
        "ANCHORED_VWAP@2",
        "VWAP_PERIODIC@1",
    ],
)
def test_clock_validation_stays_in_version_adapters(identifier, data):
    first, second = data["real"][:2]
    reader = IndicatorGraph().prepare(identifier, {})
    reader(first)
    with pytest.raises(AppError):
        reader(
            replace(
                second,
                open_time_ms=second.open_time_ms + 3600000,
                close_time_ms=second.close_time_ms + 3600000,
            )
        )


@pytest.mark.parametrize(
    "identifier,parameters",
    [
        ("MA_RIBBON@1", {}),
        ("MA_RIBBON@2", {}),
        ("ANCHORED_VWAP@1", {}),
        ("ANCHORED_VWAP@2", {}),
        ("DAILY_TWAP@1", {}),
        ("TWAP@2", {}),
        ("PIVOTS_STANDARD@1", {}),
        ("PIVOTS_STANDARD@2", {}),
    ],
)
def test_prefix_causality_and_repeated_reads(identifier, parameters, data):
    candles = data["boundaries"]
    full = IndicatorGraph().prepare(identifier, parameters)
    expected = [full(candle) for candle in candles]
    prefix = IndicatorGraph().prepare(identifier, parameters)
    for candle, values in zip(candles[:60], expected[:60], strict=True):
        assert prefix(candle) == values
        assert prefix(candle) == values
