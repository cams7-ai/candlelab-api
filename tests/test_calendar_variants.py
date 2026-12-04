from dataclasses import replace
from decimal import Decimal as D, localcontext
import pytest
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.numbers import INDICATOR_CONTEXT
from test_tutorial import candles


def daily():
    data = candles([10, 11])
    return [
        replace(
            data[0],
            open_time_ms=0,
            close_time_ms=86399999,
            open=D(9),
            high=D(12),
            low=D(8),
            close=D(10),
        ),
        replace(
            data[1],
            open_time_ms=86400000,
            close_time_ms=172799999,
            open=D(11),
            high=D(12),
            low=D(10),
            close=D(11),
        ),
    ]


@pytest.mark.parametrize(
    "method,pivot,r1,s1",
    [
        ("traditional", "10", "12", "8"),
        ("fibonacci", "10", "11.528", "8.472"),
        ("woodie", "10.5", "13", "9"),
        ("classic", "10", "12", "8"),
        ("dm", "10.5", "13", "9"),
        (
            "camarilla",
            "10",
            "10.366666666666666666666666666666666666666666666667",
            "9.6333333333333333333333333333333333333333333333333",
        ),
    ],
)
def test_pivots_previous_complete_period_manual(method, pivot, r1, s1):
    graph = IndicatorGraph()
    read = graph.prepare("PIVOTS_STANDARD@2", dict(method=method))
    first, second = daily()
    assert all(v is None for v in read(first).values())
    result = read(second)
    assert result["pivot"] == D(pivot)
    assert abs(result["r1"] - D(r1)) < D("1e-40")
    assert abs(result["s1"] - D(s1)) < D("1e-40")
    assert read(second) == result


@pytest.mark.parametrize("weighted,identifier", [(True, "ANCHORED_VWAP@2"), (False, "TWAP@2")])
def test_average_anchors_and_bands_manual(weighted, identifier):
    data = daily()
    data = [replace(data[0], base_volume=D(1)), replace(data[1], base_volume=D(3))]
    read = IndicatorGraph().prepare(
        identifier, dict(anchor="dataset", source="close", deviations="0")
    )
    assert read(data[0])["value"] == 10
    with localcontext(INDICATOR_CONTEXT):
        expected = D("10.75") if weighted else D("10.5")
        assert read(data[1]) == dict(value=expected, upper=expected, lower=expected)


def test_ribbon_variants_match_independent_public_kernel_requests():
    data = candles(range(100, 180))
    for average, identifier in [
        ("sma", "SMA@1"),
        ("ema", "EMA@2"),
        ("wma", "WMA@1"),
        ("smma", "SMMA@1"),
        ("vwma", "VWMA@1"),
    ]:
        graph = IndicatorGraph()
        ribbon = graph.prepare("MA_RIBBON@2", dict(average_type=average))
        short = graph.prepare(identifier, dict(period=5))
        for c in data:
            with localcontext(INDICATOR_CONTEXT):
                assert ribbon(c)["short"] == short(c)["value"]


def test_correlation_prices_mode_differs_from_returns():
    import json

    data = candles([100, 110, 90, 105])
    comparison = [100, 105, 110, 120]
    parameters = dict(
        period=3,
        mode="prices",
        comparison_json=json.dumps(
            [
                dict(
                    open_time_ms=c.open_time_ms,
                    close_time_ms=c.close_time_ms,
                    close=str(comparison[i]),
                )
                for i, c in enumerate(data)
            ]
        ),
    )
    read = IndicatorGraph().prepare("CORRELATION@2", parameters)
    result = [read(c)["value"] for c in data]
    assert result[:2] == [None, None] and result[2] is not None
    from statistics import correlation

    assert abs(float(result[-1]) - correlation([110, 90, 105], [105, 110, 120])) < 1e-12
