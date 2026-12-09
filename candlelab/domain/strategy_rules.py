"""Shared predicates and feature evaluation; executors retain their own clocks."""

from decimal import Decimal


def over(a, b, old_a, old_b):
    return all(value is not None for value in (a, b, old_a, old_b)) and old_a <= old_b and a > b


def under(a, b, old_a, old_b):
    return all(value is not None for value in (a, b, old_a, old_b)) and old_a >= old_b and a < b


def feature_values(features, graph, candle):
    values = {}
    for feature in features:
        result = graph.read(feature.indicator, feature.parameters, candle)
        values.update({key: result[source] for key, source in feature.fields.items()})
    return values


def rsi_signals(current, previous, oversold, overbought):
    """Recover from oversold or leave overbought; equality is not a crossing."""
    if current is None or previous is None:
        return False, False
    lower, upper = Decimal(oversold), Decimal(overbought)
    return over(current, lower, previous, lower), under(current, upper, previous, upper)


def consecutive_signals(state, current, reference, confirmations):
    """Track independent rising/falling streaks, resetting on gaps or equality."""
    state.up_count = state.up_count + 1 if reference is not None and current > reference else 0
    state.down_count = state.down_count + 1 if reference is not None and current < reference else 0
    return state.up_count >= confirmations, state.down_count >= confirmations



def votes_match(votes, rule):
    return all(votes) if rule == "all" else any(votes)
