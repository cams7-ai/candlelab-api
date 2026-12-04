"""Executable rules from the tutorial, with explicit simulation assumptions."""

from collections import deque

from decimal import localcontext

from candlelab.domain.components import RECIPES, RULES, RuleContext, evaluate_rules, atr_exit
from candlelab.domain.indicators.runtime import IndicatorGraph
from candlelab.domain.strategy_features import feature_values
from candlelab.domain.individual_rules import INDIVIDUAL_RULES
from candlelab.domain.risk import percentage_stop
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import INDICATOR_CONTEXT
from candlelab.domain.strategy_types import Evaluation, StrategySpec
from candlelab.domain.tutorial_data import (
    REQUIREMENTS,
    parameter_model,
    rows_from_json,
)

from candlelab.domain.tutorial_catalog import (
    RISK,
    DEFINITIONS,
    COMPONENT_FIELDS,
    FILTER_KINDS,
    COMPONENT_RULES,
    recipe_components,
)


class TutorialStrategy:
    def __init__(self, p, kind, rule_version=1):
        self.p, self.kind = p, kind
        self.rule_version = rule_version
        self.history = deque(
            maxlen=max(
                getattr(p, "lookback", 20),
                getattr(p, "roc_period", 5) + 1,
                getattr(p, "volume_period", 20),
            )
        )
        self.indicator_graph = IndicatorGraph()
        self.rows = rows_from_json(p.auxiliary_json, kind) if kind in REQUIREMENTS else {}
        self.ratios = deque(maxlen=getattr(p, "period", 20))
        self.previous = {}
        self.entry = self.trail = self.level = self.spacing = self.center = None
        self.position = False
        self.count, self.buy_count, self.held = 0, 0, 0
        self.disabled = False
        self.grid_regimes = []
        self.last_evaluation = None
        self.last_open_time_ms = None

    def on_fill(self, side, price):
        if side == "BUY":
            self.position, self.entry, self.held = True, price, 0
            self.buy_count += 1
            self.trail = None
        else:
            self.position, self.entry, self.trail = False, None, None

    def row(self, candle):
        if self.kind not in REQUIREMENTS:
            return {}
        if candle.open_time_ms not in self.rows:
            raise invalid("auxiliary_json", f"Observação ausente: {candle.open_time_ms}.")
        return self.rows[candle.open_time_ms]

    def on_close(self, c):
        with localcontext(INDICATOR_CONTEXT):
            result = self._close(c)
            self.last_evaluation = result
            self.last_open_time_ms = c.open_time_ms
            return result

    def _close(self, c):
        p, kind, old = self.p, self.kind, self.previous
        self.count += 1
        self.held += int(self.position)
        row = self.row(c)
        features = feature_values(kind, p, c, self.indicator_graph)
        previous_c = self.history[-1] if self.history else None
        values, ready, buy, sell, order = {}, False, False, False, None
        reason = "RULE_NOT_MET"
        fast, slow = features["fast"], features["slow"]
        cross = (
            fast is not None
            and slow is not None
            and old.get("fast") is not None
            and old.get("slow") is not None
            and old["fast"] <= old["slow"]
            and fast > slow
        )
        frame = RuleContext(
            {
                **features,
                "p": p,
                "rule_version": self.rule_version,
                "kind": kind,
                "old": old,
                "c": c,
                "row": row,
                "previous_c": previous_c,
                "cross": cross,
                "state": self,
            }
        )
        if kind in FILTER_KINDS:
            frame.ready, frame.buy = True, True
        if kind == "ATR_EXIT":
            frame.ready = features["atr"] is not None
        if kind in INDIVIDUAL_RULES:
            INDIVIDUAL_RULES[kind](frame)
        elif kind == "GRID_TRADING":
            RULES["GRID_TRADING"](frame)
            RULES["GRID_ORDERS"](frame)
        else:
            evaluate_rules(kind, frame)
        values, ready, buy, sell, order, reason = (
            frame.values,
            frame.ready,
            frame.buy,
            frame.sell,
            frame.order,
            frame.reason,
        )
        if self.position and hasattr(p, "stop_pct"):
            # Stop thresholds use only data available before this close.
            if percentage_stop(c.close, self.entry, p.stop_pct):
                sell, order, reason = True, None, "STOP_CLOSE"
            if kind in ("BREAKOUT", "ATR_EXIT") or "ATR_EXIT" in RECIPES.get(kind, ()):
                frame.values, frame.sell, frame.reason = values, sell, reason
                atr_exit(frame)
                values, sell, reason = frame.values, frame.sell, frame.reason
        side = (
            "SELL"
            if self.position and sell
            else "BUY"
            if buy and (not self.position or kind == "DCA")
            else None
        )
        if not ready:
            side, reason = None, "WARMUP"
        elif side and reason == "RULE_NOT_MET":
            reason = kind + "_" + side
        self.previous = {
            key: features[key]
            for key in ("fast", "slow", "ema", "roc", "lower", "rsi", "macd", "signal", "vwap")
        }
        self.history.append(c)
        permission = bool(buy) if kind in FILTER_KINDS else None
        if permission is not None:
            side = None
        return Evaluation(values, ready, side, reason, order, permission)


def register(registry):
    for index, (kind, name, fields, rules, limitations) in enumerate(DEFINITIONS):
        params = parameter_model(kind, {**({} if kind in ("DCA", "ARBITRAGE") else RISK), **fields})
        registry[kind + "@1"] = StrategySpec(
            name,
            params,
            lambda p, k=kind: TutorialStrategy(p, k),
            category="individual" if index < 12 else "combination",
            rules=rules,
            limitations=limitations,
            required_data=REQUIREMENTS.get(kind, []),
            components=recipe_components(kind),
        )

    for kind, (name, fields, role) in COMPONENT_FIELDS.items():
        registry[kind + "@1"] = StrategySpec(
            name,
            parameter_model(kind, fields),
            lambda p, k=kind: TutorialStrategy(p, k),
            category="individual",
            composition_role=role,
            rules=COMPONENT_RULES[kind],
            required_data=REQUIREMENTS.get(kind, []),
        )
