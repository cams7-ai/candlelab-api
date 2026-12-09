"""Numeric boundaries, execution clocks and the scope of structural auditing."""

import importlib.util
from decimal import Decimal as D, Inexact, localcontext
from fractions import Fraction as F
from pathlib import Path

import pytest

from candlelab.domain.execution_events import append_event
from candlelab.domain.orders import allocation_budget, floor_qty, purchase_quantity, slippage_price
from candlelab.domain.risk import (
    atr_stop_price,
    close_short_pnl,
    drawdown_percent,
    percentage_stop,
    percentage_stop_price,
    percentage_target_price,
    trailing_atr,
    update_drawdown,
)
from candlelab.domain.strategy_rules import votes_match


def test_drawdown_uses_historical_peak_and_never_forgets_a_larger_loss():
    peak, maximum = D(100), F(0)
    for value, expected_peak, expected_maximum in [
        (100, 100, F(0)),
        (120, 120, F(0)),
        (90, 120, F(1, 4)),
        (60, 120, F(1, 2)),
        (130, 130, F(1, 2)),
        (104, 130, F(1, 2)),
    ]:
        peak, maximum = update_drawdown(peak, maximum, D(value))
        assert (peak, maximum) == (D(expected_peak), expected_maximum)
    assert drawdown_percent(maximum) == D(50)


def test_drawdown_keeps_the_callers_decimal_precision_and_traps():
    with localcontext() as context:
        context.prec = 6
        context.traps[Inexact] = False
        assert drawdown_percent(F(1, 3)) == D("33.3333")
        context.traps[Inexact] = True
        with pytest.raises(Inexact):
            update_drawdown(D("100.00009"), F(0), D("0.00000001"))
    with pytest.raises(ZeroDivisionError):
        update_drawdown(D(0), F(0), D(0))


def test_short_cover_preserves_grouped_decimal_subtractions():
    with localcontext() as context:
        context.prec = 3
        context.traps[Inexact] = False
        assert close_short_pnl(D(1000), D(1), D(1000), D(1)) == D(0)


def test_price_levels_and_atr_trailing_never_move_backwards():
    assert percentage_stop_price(D(100), "5") == D(95)
    assert percentage_target_price(D(100), "9") == D(109)
    assert percentage_stop(D(95), D(100), "5")
    assert not percentage_stop(D("95.00001"), D(100), "5")
    assert atr_stop_price(D(120), D(3), "2") == D(114)
    assert trailing_atr(D(120), D(3), "2", None) == D(114)
    assert trailing_atr(D(120), D(3), "2", D(115)) == D(115)
    assert trailing_atr(D(121), D(3), "2", D(114)) == D(115)


def test_sizing_floors_exact_fractions_to_the_quantity_step():
    assert floor_qty(F(1, 3), D(".07"), D(".0001")) == D("4.7619")
    assert floor_qty(D(0), D(3), D(".01")) == D(0)
    assert purchase_quantity(D(1000), D(1000), D(3), D(0), D(".01")) == D("333.33")
    assert allocation_budget(D(1000), "83") == D(830)


@pytest.mark.parametrize("side,expected", [("BUY", D("100.1")), ("SELL", D("99.9"))])
def test_slippage_keeps_the_direction_and_multiplier(side, expected):
    assert slippage_price(D(100), D(".001"), side) == expected


def test_events_keep_sequence_timestamps_zero_and_policy_specific_fields():
    events = []
    first = append_event(events, "signal", "BUY", 0, 0, reason="TEST", order_type="STOP_NEXT_BAR@1")
    second = append_event(
        events, "fill", "BUY", 0, 59999, signal_id=first["id"], time_resolution="CLOSE"
    )
    assert first == {
        "id": "event-1",
        "seq": 1,
        "kind": "signal",
        "side": "BUY",
        "open_time_ms": 0,
        "occurred_at_ms": 0,
        "reason": "TEST",
        "order_type": "STOP_NEXT_BAR@1",
    }
    assert second["id"] == "event-2" and second["seq"] == 2
    assert second["occurred_at_ms"] == 59999 and second["time_resolution"] == "CLOSE"
    assert events == [first, second]


@pytest.mark.parametrize(
    "votes,rule,expected",
    [
        ([], "all", True),
        ([], "any", False),
        ([True, False], "all", False),
        ([True, False], "any", True),
        ([True, True], "all", True),
    ],
)
def test_voting_keeps_empty_set_semantics_for_the_callers_to_gate(votes, rule, expected):
    assert votes_match(votes, rule) is expected


def audit_module():
    path = Path(__file__).parents[1] / "scripts/audit_strategy_logic.py"
    spec = importlib.util.spec_from_file_location("audit_strategy_logic", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_structural_audit_finds_renamed_calculations_within_and_across_modules(tmp_path):
    module = audit_module()
    paths = [tmp_path / "first.py", tmp_path / "second.py"]
    paths[0].write_text(
        "def first(peak, maximum, value):\n    peak=max(peak,value)\n    maximum=max(maximum,Fraction(peak-value)/Fraction(peak))\n"
    )
    paths[1].write_text(
        "def second(high, worst, equity):\n    high=max(high,equity)\n    worst=max(worst,Fraction(high-equity)/Fraction(high))\n"
    )
    groups = module.audit(paths)["duplicate_calculation_blocks"]
    assert any({item["file"] for item in group} == {"first.py", "second.py"} for group in groups)


def test_structural_audit_does_not_merge_different_constants_or_operators(tmp_path):
    module = audit_module()
    paths = [tmp_path / (str(i) + ".py") for i in range(3)]
    for path, expression in zip(
        paths, ["((a+D('1'))*b)/c", "((x+D('2'))*y)/z", "((q-D('1'))*r)/s"]
    ):
        path.write_text("def calculate(a,b,c,x,y,z,q,r,s):\n    return " + expression + "\n")
    assert module.audit(paths)["duplicate_calculation_blocks"] == []


def test_strategy_calculations_have_no_repeated_blocks_under_the_audit_criterion():
    module = audit_module()
    root = Path(__file__).parents[1] / "candlelab/domain"
    report = module.audit([root / (name + ".py") for name in module.MODULES])
    assert report["modules_reviewed"] == 26
    assert report["duplicate_calculation_blocks"] == []
