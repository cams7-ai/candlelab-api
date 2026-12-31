"""Versioned causal multi-timeframe clock; primary-only engines remain unchanged."""

from bisect import bisect_right
from collections import deque
from dataclasses import replace
from decimal import Decimal, localcontext
from typing import Literal
from pydantic import Field, StrictBool, StrictInt
from candlelab.domain.candle_aggregation import (
    aggregate_ohlc,
    candle_ohlc,
    contiguous_bar,
)
from candlelab.domain.strategy_types import Parameters
from candlelab.domain.numbers import INDICATOR_CONTEXT, MONEY_CONTEXT, wire
from candlelab.domain.errors import invalid

LEGACY_CONTRACT = "SECONDARY_SIGNALS@1"
PREVIOUS_CONTRACT = "SECONDARY_SIGNALS@2"
HISTORICAL_PRIMARY_CONTRACT = "SECONDARY_SIGNALS@3"
CONTRACT = "SECONDARY_SIGNALS@4"
FAST_CONTRACT = "SECONDARY_SIGNALS@5"
MODERN_CONTRACTS = (CONTRACT, FAST_CONTRACT)


class SecondarySignals(Parameters):
    dataset_id: str = Field(min_length=1, max_length=128)
    interval: Literal["1m", "3m", "5m", "15m", "30m"]
    warmup_basis: Literal["primary", "secondary"] = "primary"
    trend_filter: StrictBool = True
    confirmation_filter: StrictBool = True
    body_filter: StrictBool = True
    cooldown_filter: StrictBool = True
    context_period: StrictInt = Field(default=20, ge=2, le=500)
    confirmations: StrictInt = Field(default=2, ge=1, le=5)
    cooldown_bars: StrictInt = Field(default=3, ge=0, le=1000)
    min_body_ratio: str = Field(
        default="0.25", pattern=r"^(?:0(?:\.\d{1,8})?|1(?:\.0{1,8})?)$", max_length=12
    )
    execute_on_secondary: StrictBool = Field(default=False, exclude_if=lambda value: not value)


def contract_for(config: SecondarySignals) -> str:
    return FAST_CONTRACT if config.execute_on_secondary else CONTRACT


def validate_secondary_prices(primary, secondary, primary_ms, secondary_ms, *, check_volume=False):
    """Reject gaps and divergent OHLC before evaluating the secondary signal clock."""
    if not primary:
        raise invalid("secondary_signals", "Dataset principal vazio.")
    start, stop = primary[0].open_time_ms, primary[-1].close_time_ms + 1
    rows = [c for c in secondary if start <= c.open_time_ms < stop]
    expected = (stop - start) // secondary_ms
    if len(rows) != expected or not contiguous_bar(rows, start, secondary_ms):
        raise invalid(
            "secondary_signals",
            "A fonte secundária precisa cobrir integralmente o principal, sem lacunas.",
        )
    if any(
        c.low > min(c.open, c.close) or c.high < max(c.open, c.close) or c.low > c.high
        for c in rows
    ):
        raise invalid("secondary_signals", "OHLC secundário inválido.")
    ratio = primary_ms // secondary_ms
    if len(rows) != len(primary) * ratio:
        raise invalid(
            "secondary_signals",
            "O principal contém lacunas ou intervalos incompatíveis.",
        )
    for i, c in enumerate(primary):
        group = rows[i * ratio : (i + 1) * ratio]
        if c.open_time_ms != start + i * primary_ms or candle_ohlc(c) != aggregate_ohlc(group):
            raise invalid("secondary_signals", "OHLC agregado do secundário diverge do principal.")
        if check_volume:
            with localcontext(MONEY_CONTEXT):
                volume = sum((bar.base_volume for bar in group), Decimal(0))
                if abs(volume - c.base_volume) > Decimal("0.00000001"):
                    raise invalid(
                        "secondary_signals",
                        "Volume base agregado do secundário diverge do principal (tolerância absoluta: 0,00000001).",
                    )
    return rows


class SecondarySignalFilter:
    """Filter BUY candidates only; exits and risk processing keep their native timing."""

    def __init__(
        self,
        strategy,
        primary,
        config,
        *,
        execution_contract=LEGACY_CONTRACT,
        allow_additions=False,
    ):
        self.modern = execution_contract in MODERN_CONTRACTS
        self.allow_additions = self.modern and allow_additions
        self.last_buy_at_ms = None
        self.strategy = strategy
        self.primary = iter(primary)
        self.next_primary = next(self.primary, None)
        self.config = config
        self.closes = deque(maxlen=config.context_period)
        self.mean = self.previous_mean = None
        self.last_primary_close = None
        self.previous_close = None
        self.streak = 0
        self.index = -1
        self.last_entry = -config.cooldown_bars - 1
        self.position = False
        self.candidate_side = None

    def __getattr__(self, name):
        return getattr(self.strategy, name)

    def on_fill(self, side, price):
        self.position = side == "BUY"
        if hasattr(self.strategy, "on_fill"):
            self.strategy.on_fill(side, price)

    def entry_block_at(self, at_ms):
        if self.modern and self.config.cooldown_filter and self.last_buy_at_ms is not None:
            from candlelab.domain.candles import INTERVALS

            if (
                at_ms - self.last_buy_at_ms
                < self.config.cooldown_bars * INTERVALS[self.config.interval]
            ):
                return "SECONDARY_COOLDOWN"
        return None

    def on_execution(self, side, price, *, at_ms, order_context=None):
        self.position = side == "BUY"
        if side == "BUY":
            self.last_buy_at_ms = at_ms
        if hasattr(self.strategy, "on_order_fill"):
            self.strategy.on_order_fill(side, price, order_context)
        elif hasattr(self.strategy, "on_fill"):
            self.strategy.on_fill(side, price)

    def on_close(self, candle):
        self.index += 1
        with localcontext(INDICATOR_CONTEXT):
            while (
                self.next_primary is not None
                and self.next_primary.close_time_ms <= candle.close_time_ms
            ):
                self.last_primary_close = self.next_primary.close
                self.closes.append(self.last_primary_close)
                if len(self.closes) == self.config.context_period:
                    self.previous_mean, self.mean = (
                        self.mean,
                        sum(self.closes) / len(self.closes),
                    )
                self.next_primary = next(self.primary, None)
            bullish = candle.close > candle.open and (
                self.previous_close is None or candle.close > self.previous_close
            )
            self.streak = self.streak + 1 if bullish else 0
            self.previous_close = candle.close
            evaluation = self.strategy.on_close(candle)
            self.candidate_side = evaluation.side if evaluation.ready else None
            if not evaluation.ready or evaluation.side is None:
                return evaluation
            if (evaluation.side == "BUY" and self.position and not self.allow_additions) or (
                evaluation.side == "SELL" and not self.position
            ):
                return replace(evaluation, side=None, reason="SECONDARY_NO_POSITION_CHANGE")
            if evaluation.side == "SELL":
                return evaluation
            body = (
                abs(candle.close - candle.open) / (candle.high - candle.low)
                if candle.high > candle.low
                else Decimal(0)
            )
            reason = None
            if self.config.trend_filter and self.mean is None:
                reason = "SECONDARY_CONTEXT_WARMUP"
            elif self.config.trend_filter and (
                self.last_primary_close <= self.mean
                or (self.previous_mean is not None and self.mean < self.previous_mean)
            ):
                reason = "SECONDARY_PRIMARY_TREND"
            elif self.config.confirmation_filter and self.streak < self.config.confirmations:
                reason = "SECONDARY_CONFIRMATION"
            elif self.config.body_filter and body < Decimal(self.config.min_body_ratio):
                reason = "SECONDARY_SMALL_BODY"
            elif (
                not self.modern
                and self.config.cooldown_filter
                and self.index - self.last_entry <= self.config.cooldown_bars
            ):
                reason = "SECONDARY_COOLDOWN"
            if reason:
                return replace(evaluation, side=None, reason=reason)
            if not self.modern:
                self.last_entry = self.index
            return evaluation


def simulate_secondary(
    candles,
    strategy_id,
    parameters,
    initial_cash,
    fee_rate,
    quantity_step,
    *,
    secondary_candles,
    secondary_config,
    base_runner,
    secondary_contract=None,
    **kwargs,
):
    primary = list(candles)
    config = SecondarySignals.model_validate(secondary_config)
    if secondary_contract is None:
        secondary_contract = contract_for(config)
    if (secondary_contract == FAST_CONTRACT) != config.execute_on_secondary:
        raise invalid("secondary_signals", "O relógio de execução diverge do contrato secundário.")
    from candlelab.domain.candles import INTERVALS

    primary_ms = primary[0].close_time_ms - primary[0].open_time_ms + 1
    rows = validate_secondary_prices(
        primary,
        list(secondary_candles),
        primary_ms,
        INTERVALS[config.interval],
        check_volume=secondary_contract in MODERN_CONTRACTS,
    )
    if secondary_contract in (*MODERN_CONTRACTS, HISTORICAL_PRIMARY_CONTRACT, PREVIOUS_CONTRACT):
        if secondary_contract == PREVIOUS_CONTRACT:
            # @2 always counted warmup on the secondary and enabled every entry filter.
            config = config.model_copy(
                update=dict(
                    warmup_basis="secondary",
                    trend_filter=True,
                    confirmation_filter=True,
                    body_filter=True,
                    cooldown_filter=True,
                )
            )
        from candlelab.domain.primary_execution import simulate_primary_execution

        result = simulate_primary_execution(
            primary,
            rows,
            strategy_id,
            parameters,
            initial_cash,
            fee_rate,
            quantity_step,
            config=config,
            secondary_contract=secondary_contract,
            **kwargs,
        )
    elif secondary_contract == LEGACY_CONTRACT:
        config = config.model_copy(
            update=dict(
                warmup_basis="secondary",
                trend_filter=True,
                confirmation_filter=True,
                body_filter=True,
                cooldown_filter=True,
            )
        )
        result = base_runner(
            rows,
            strategy_id,
            parameters,
            initial_cash,
            fee_rate,
            quantity_step,
            signal_context=(primary, config),
            **kwargs,
        )
    else:
        raise invalid("secondary_signals", "Contrato secundário incompatível.")
    opens = [c.open_time_ms for c in primary]

    def anchor(at):
        return opens[max(0, bisect_right(opens, at) - 1)]

    # Signal anchors remain on the lower clock. Fills use primary anchors but keep exact times.
    for event in result["events"]:
        if event["kind"] != "signal":
            event["execution_open_time_ms"] = event["open_time_ms"]
            event["open_time_ms"] = anchor(event["occurred_at_ms"])
    result["events"].sort(key=lambda e: (e["open_time_ms"], e["seq"]))
    if secondary_contract in MODERN_CONTRACTS:
        result["equity_secondary"] = [dict(point) for point in result["equity"]]
    for kind in ("indicators", "equity"):
        grouped = {}
        for point in result[kind]:
            key = anchor(point["open_time_ms"])
            grouped[key] = dict(point, open_time_ms=key)
        result[kind] = list(grouped.values())
    if secondary_contract in MODERN_CONTRACTS:
        from fractions import Fraction
        from candlelab.domain.risk import update_drawdown, drawdown_percent

        with localcontext(MONEY_CONTEXT):
            peak, drawdown = initial_cash, Fraction(0)
            for point in result["equity"]:
                peak, drawdown = update_drawdown(peak, drawdown, Decimal(point["equity"]))
            result["summary"]["max_drawdown_primary_pct"] = wire(drawdown_percent(drawdown))
    return result
