"""Boundary cases for shared rules used by distinct strategy contracts."""

from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from candlelab.domain.strategy_rules import consecutive_signals, rsi_signals
from candlelab.domain.report_strategies import consecutive, confirmed_ma


@pytest.mark.parametrize(
    "previous,current,expected",
    [
        (None, None, (False, False)),
        (None, D(31), (False, False)),
        (D(29), None, (False, False)),
        (D(29), D(30), (False, False)),
        (D(30), D(31), (True, False)),
        (D(29), D(31), (True, False)),
        (D(31), D(31), (False, False)),
        (D(71), D(70), (False, False)),
        (D(70), D(69), (False, True)),
        (D(71), D(69), (False, True)),
        (D(29), D(71), (True, False)),
        (D(71), D(29), (False, True)),
    ],
)
def test_rsi_crossings_preserve_missing_values_equality_and_direction(previous, current, expected):
    assert rsi_signals(current, previous, "30", "70") == expected


def test_streaks_reset_on_missing_reference_equality_or_change_of_direction():
    state = SimpleNamespace(up_count=0, down_count=0)
    frames = [
        (10, None),
        (11, 10),
        (12, 11),
        (12, 12),
        (11, 12),
        (10, 11),
        (0, 0),
        (1, 0),
    ]
    counts = [(0, 0), (1, 0), (2, 0), (0, 0), (0, 1), (0, 2), (0, 0), (1, 0)]
    signals = [
        (False, False),
        (False, False),
        (True, False),
        (False, False),
        (False, False),
        (False, True),
        (False, False),
        (False, False),
    ]
    for (current, reference), expected_counts, expected_signals in zip(frames, counts, signals):
        assert (
            consecutive_signals(
                state, D(current), D(reference) if reference is not None else None, 2
            )
            == expected_signals
        )
        assert (state.up_count, state.down_count) == expected_counts
    assert consecutive_signals(state, D(2), None, 2) == (False, False)
    assert (state.up_count, state.down_count) == (0, 0)


@pytest.mark.parametrize(
    "rule,names,threshold",
    [
        (consecutive, ("up_count", "down_count"), 2),
        (confirmed_ma, ("above_count", "below_count"), 3),
    ],
)
def test_report_adapters_preserve_output_names_and_their_own_thresholds(rule, names, threshold):
    state = SimpleNamespace(
        up_count=0,
        down_count=0,
        previous_candle=SimpleNamespace(close=D(10)),
        p=SimpleNamespace(count=2, confirmations=3),
    )
    for index in range(1, 4):
        values = {"sma": D(10)}
        assert rule(state, SimpleNamespace(close=D(11)), values, {}) == (
            index >= threshold,
            False,
        )
        assert values[names[0]] == D(index)
        assert values[names[1]] == D(0)
        assert isinstance(values[names[0]], D)
