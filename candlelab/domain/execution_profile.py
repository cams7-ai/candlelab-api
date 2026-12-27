"""Explicit opt-in common Spot execution; historical engines remain replayable."""

from decimal import Decimal as D, localcontext, Inexact
from typing import Literal
from pydantic import Field, model_validator
from candlelab.domain.candle_aggregation import aggregate_ohlc, candle_ohlc, contiguous_bar
from candlelab.domain.strategy_types import Parameters
from candlelab.domain.observation import observe, observe_candle
from candlelab.domain.errors import invalid
from candlelab.domain.execution_events import append_event
from candlelab.domain.numbers import MONEY_CONTEXT, NUMERIC_POLICY, wire
from candlelab.domain.portfolio import Portfolio
from candlelab.domain.orders import OrderIntent, slippage_price, allocation_budget
from candlelab.domain.risk import percentage_stop_price, percentage_target_price
from candlelab.domain.stop_orders import StopOrderIntent


class ExecutionProfile(Parameters):
    contract: Literal["UNIFORM_SPOT@1"] = "UNIFORM_SPOT@1"
    slippage_bps: str = Field(default="5", pattern=r"^\d+(?:\.\d{1,12})?$", max_length=30)
    min_notional: str = Field(default="5", pattern=r"^\d+(?:\.\d{1,12})?$", max_length=30)
    allocation_pct: str = Field(default="95", pattern=r"^\d+(?:\.\d{1,12})?$", max_length=30)
    stop_loss_pct: str = Field(default="0", pattern=r"^\d+(?:\.\d{1,12})?$", max_length=30)
    take_profit_pct: str = Field(default="0", pattern=r"^\d+(?:\.\d{1,12})?$", max_length=30)
    end_policy: Literal["keep_open", "liquidate"] = "liquidate"
    intrabar_dataset_id: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def bounds(self):
        if (
            not D(0) <= D(self.slippage_bps) <= 1000
            or not 0 <= D(self.min_notional) <= D("1e12")
            or not 0 < D(self.allocation_pct) <= 100
            or not 0 <= D(self.stop_loss_pct) < 100
            or not 0 <= D(self.take_profit_pct) <= 1000
        ):
            raise ValueError("Custos, orçamento ou proteções fora dos limites do contrato.")
        for key in [
            "slippage_bps",
            "min_notional",
            "allocation_pct",
            "stop_loss_pct",
            "take_profit_pct",
        ]:
            setattr(self, key, wire(D(getattr(self, key))))
        return self


def _take_minutes(minutes, index, count):
    return minutes[index : index + count], index + count


def validate_intrabar(primary, minutes):
    """Exact primary OHLC reconstruction; no missing/extra minutes or symbol inference."""
    primary = list(primary)
    minutes = list(minutes)
    index = 0
    for c in primary:
        duration = c.close_time_ms - c.open_time_ms + 1
        if duration <= 60000 or duration % 60000:
            raise invalid(
                "intrabar_dataset_id",
                "O dataset principal deve ter barras maiores que 1m e múltiplas de 1m.",
            )
        count = duration // 60000
        part, index = _take_minutes(minutes, index, count)
        if len(part) != count or not contiguous_bar(part, c.open_time_ms, 60000):
            raise invalid(
                "intrabar_dataset_id",
                "As intrabarras devem cobrir exatamente cada candle principal, sem lacunas.",
            )
        if aggregate_ohlc(part) != candle_ohlc(c):
            raise invalid(
                "intrabar_dataset_id", "OHLC agregado das intrabarras diverge do dataset principal."
            )
    if index != len(minutes):
        raise invalid("intrabar_dataset_id", "O dataset intrabar contém minutos extras.")


def validate_profile_strategy(spec):
    if spec.required_data:
        raise invalid(
            "execution",
            "O contrato comum exige OHLCV Spot; execuções atômicas multiativos mantêm seu contrato próprio.",
        )


def simulate_profile(
    candles,
    strategy_id,
    parameters,
    initial_cash,
    fee_rate,
    quantity_step,
    profile,
    heartbeat=None,
    intrabars=None,
    apply_daily_risk=True,
    signal_context=None,
):
    from candlelab.domain.strategies import resolve
    from candlelab.domain.indicators.runtime import bind_indicators

    spec, p = resolve(strategy_id, parameters)
    validate_profile_strategy(spec)
    strategy = spec.factory(p)
    bind_indicators(strategy)
    if signal_context is not None:
        from candlelab.domain.secondary_signals import SecondarySignalFilter

        strategy = SecondarySignalFilter(strategy, *signal_context)
    from candlelab.domain.series import strategy_series

    metadata = strategy_series(strategy_id, p.model_dump())
    options = ExecutionProfile.model_validate(profile)
    primary = list(candles)
    if not primary:
        raise invalid("dataset", "Dataset vazio.")
    minutes = list(intrabars) if intrabars is not None else None
    if minutes is not None:
        validate_intrabar(primary, minutes)
    portfolio = Portfolio(initial_cash, fee_rate, quantity_step)
    # The daily gate belongs to the strategy, independently of common order costs.
    # Old stored engine policies can explicitly replay without the corrected gate.
    risk = None
    if strategy_id == "TV_BAR_UP_DOWN@1" and apply_daily_risk:
        from candlelab.domain.protected_engine import RiskState

        risk = RiskState("daily", p)
    events = []
    points = []
    equity = []
    evaluations = []
    pending = None
    entry = None
    minute_index = 0
    observed = False
    slip = D(options.slippage_bps) / 10000

    def event(kind, side, c, at, **details):
        return append_event(events, kind, side, c.open_time_ms, at, **details)

    def fill(side, price, c, bar, signal, reason, at):
        nonlocal entry
        price = slippage_price(price, slip, side)
        limit = (signal.get("order") or {}).get("limit_price")
        if limit is not None:
            price = min(price, D(limit)) if side == "BUY" else max(price, D(limit))

        def record(qty, effective, gross, fee):
            return event(
                "fill",
                side,
                c,
                at,
                signal_id=signal["id"],
                reason=reason,
                price=wire(effective),
                quantity=wire(qty),
                gross=wire(gross),
                fee=wire(fee),
                order_type=signal.get("order_type", "MARKET"),
                time_resolution=(
                    "CLOSE"
                    if signal.get("order_type") == "MARKET_CLOSE"
                    else "1m"
                    if minutes is not None
                    else "BAR"
                ),
                execution_bar_open_time_ms=bar.open_time_ms,
            )

        error = (
            portfolio.buy(
                price,
                allocation_budget(portfolio.cash, options.allocation_pct),
                D(options.min_notional),
                record,
            )
            if side == "BUY"
            else portfolio.sell(price, record)
        )
        if error:
            event("skipped", side, c, at, signal_id=signal["id"], reason=error)
        else:
            if hasattr(strategy, "on_fill"):
                strategy.on_fill(side, price)
            entry = price if side == "BUY" else None
            if risk is not None and side == "SELL":
                risk.sold()
        return error

    with localcontext(MONEY_CONTEXT) as context:
        context.traps[Inexact] = True
        for count, c in enumerate(primary, 1):
            if heartbeat and count % 100 == 0:
                heartbeat()
            if risk is not None:
                risk.new_bar(c, portfolio)
            part = [c]
            if minutes is not None:
                length = (c.close_time_ms - c.open_time_ms + 1) // 60000
                part, minute_index = _take_minutes(minutes, minute_index, length)
            exited = False
            entry_bar = None
            for bar in part:
                if risk is not None and risk.exit_pending and portfolio.qty:
                    ticket = (
                        pending
                        if pending and pending["side"] == "SELL"
                        else event(
                            "signal",
                            "SELL",
                            c,
                            bar.open_time_ms,
                            reason="DAILY_LOSS_EXIT",
                            order_type="MARKET",
                        )
                    )
                    if pending and pending["id"] != ticket["id"]:
                        event(
                            "skipped",
                            pending["side"],
                            c,
                            bar.open_time_ms,
                            signal_id=pending["id"],
                            reason="POSITION_CLOSED_BY_RISK",
                        )
                    fill("SELL", bar.open, c, bar, ticket, "DAILY_LOSS_EXIT", bar.open_time_ms)
                    pending = None
                    exited = True
                if pending is not None and not pending.get("resolved"):
                    side = pending["side"]
                    order = pending.get("order") or {}
                    is_stop = "trigger_price" in order
                    if side == "BUY" and risk is not None and risk.blocked:
                        event(
                            "skipped",
                            side,
                            c,
                            bar.open_time_ms,
                            signal_id=pending["id"],
                            reason="DAILY_LOSS_BLOCK",
                        )
                        pending["resolved"] = True
                    elif side == "BUY" and portfolio.qty or side == "SELL" and not portfolio.qty:
                        event(
                            "skipped",
                            side,
                            c,
                            bar.open_time_ms,
                            signal_id=pending["id"],
                            reason="POSITION_ALREADY_OPEN" if side == "BUY" else "NO_POSITION",
                        )
                        pending["resolved"] = True
                    elif not exited:
                        if is_stop:
                            intent = StopOrderIntent.parse(order)
                            price = intent.reference_price(bar, side)
                            # Primary-bar validity is checked once, not against every minute's duration.
                            active = intent.is_active(c)
                            ambiguous = intent.ambiguous_flat_entry(bar) if side == "BUY" else False
                        else:
                            intent = OrderIntent.parse(order)
                            if intent.maker:
                                raise invalid(
                                    "execution",
                                    "Preenchimento maker exige contrato externo de confirmação.",
                                )
                            price = intent.reference_price(bar, side)
                            active = True
                            ambiguous = False
                        if not active:
                            event(
                                "skipped",
                                side,
                                c,
                                bar.open_time_ms,
                                signal_id=pending["id"],
                                reason="ORDER_EXPIRED",
                            )
                            pending["resolved"] = True
                        elif price is not None:
                            if ambiguous:
                                event(
                                    "skipped",
                                    side,
                                    c,
                                    bar.close_time_ms,
                                    signal_id=pending["id"],
                                    reason="AMBIGUOUS_STOP_BAR",
                                )
                            else:
                                error = fill(
                                    side,
                                    price,
                                    c,
                                    bar,
                                    pending,
                                    "NEXT_BAR_EXECUTION",
                                    bar.open_time_ms if price == bar.open else bar.close_time_ms,
                                )
                                if not error:
                                    entry_bar = bar.open_time_ms if side == "BUY" else None
                                    exited = side == "SELL"
                            pending["resolved"] = True
                if portfolio.qty and entry is not None:
                    stop = (
                        percentage_stop_price(entry, options.stop_loss_pct)
                        if D(options.stop_loss_pct)
                        else None
                    )
                    target = (
                        percentage_target_price(entry, options.take_profit_pct)
                        if D(options.take_profit_pct)
                        else None
                    )
                    # Same execution bar has unknown entry/extrema ordering; stop is conservative,
                    # favorable target waits for the next observed bar. No reentry after an exit.
                    stop_hit = stop is not None and bar.low <= stop
                    target_hit = (
                        target is not None and bar.high >= target and entry_bar != bar.open_time_ms
                    )
                    if stop_hit or target_hit:
                        level = stop if stop_hit else target
                        kind = "PROTECTIVE_STOP" if stop_hit else "TAKE_PROFIT"
                        price = min(bar.open, level) if stop_hit else max(bar.open, level)
                        ticket = event(
                            "signal",
                            "SELL",
                            c,
                            bar.open_time_ms,
                            reason=kind,
                            order_type=kind,
                            trigger_price=wire(level),
                        )
                        fill(
                            "SELL",
                            price,
                            c,
                            bar,
                            ticket,
                            kind,
                            bar.open_time_ms if price == bar.open else bar.close_time_ms,
                        )
                        exited = True
            if pending is not None and not pending.get("resolved"):
                event(
                    "skipped",
                    pending["side"],
                    c,
                    c.close_time_ms,
                    signal_id=pending["id"],
                    reason="ORDER_NOT_TOUCHED",
                )
            pending = None
            evaluation = strategy.on_close(c)
            observe_candle(count, c)
            observed |= evaluation.ready
            risk_values = {}
            if risk is not None:
                risk.close_bar(c, portfolio)
                risk_values = risk.series(portfolio)
            side = "SELL" if risk is not None and risk.exit_pending else evaluation.side
            reason = (
                "DAILY_LOSS_EXIT" if risk is not None and risk.exit_pending else evaluation.reason
            )
            points.append(
                dict(
                    open_time_ms=c.open_time_ms,
                    values={
                        **dict.fromkeys(metadata),
                        **{k: wire(v) for k, v in evaluation.values.items()},
                        **{k: wire(v) for k, v in risk_values.items()},
                    },
                )
            )
            evaluations.append(
                dict(
                    open_time_ms=c.open_time_ms,
                    occurred_at_ms=c.close_time_ms,
                    ready=evaluation.ready,
                    side=side,
                    reason=reason,
                )
            )
            if side and (evaluation.ready or (risk is not None and risk.exit_pending)):
                observe("signal", side=side, reason=reason, open_time_ms=c.open_time_ms)
                order = {
                    key: wire(value) if isinstance(value, D) else value
                    for key, value in (evaluation.order or {}).items()
                }
                order_type = (
                    "STOP"
                    if "trigger_price" in order
                    else "LIMIT"
                    if "limit_price" in order
                    else "MARKET"
                )
                pending = event(
                    "signal",
                    side,
                    c,
                    c.close_time_ms,
                    reason=reason,
                    order_type=order_type,
                    order=order,
                )
                pending = dict(pending)
            equity.append(
                dict(
                    open_time_ms=c.open_time_ms,
                    cash=wire(portfolio.cash),
                    position_qty=wire(portfolio.qty),
                    equity=wire(portfolio.mark(c.close)),
                )
            )
        last = primary[-1]
        if pending:
            event(
                "skipped",
                pending["side"],
                last,
                last.close_time_ms,
                signal_id=pending["id"],
                reason="END_OF_DATASET",
            )
        if options.end_policy == "liquidate" and portfolio.qty:
            ticket = event(
                "signal",
                "SELL",
                last,
                last.close_time_ms,
                reason="END_LIQUIDATION",
                order_type="MARKET_CLOSE",
            )
            fill("SELL", last.close, last, part[-1], ticket, "END_LIQUIDATION", last.close_time_ms)
            equity[-1] = dict(
                open_time_ms=last.open_time_ms,
                cash=wire(portfolio.cash),
                position_qty="0",
                equity=wire(portfolio.mark(last.close)),
            )
        context.traps[Inexact] = False
        summary = portfolio.summary(last.close)
    return dict(
        summary=summary,
        events=events,
        indicators=points,
        equity=equity,
        ledger=portfolio.ledger,
        evaluations=evaluations,
        diagnostics=[] if observed else ["NO_READY_CANDLES"],
        numeric_policy=NUMERIC_POLICY,
    )
