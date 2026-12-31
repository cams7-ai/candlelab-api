"""Secondary close decisions with versioned primary or secondary opening fills.

One pending intention, first accepted signal retained until a primary opening.
An opposing strategy signal cancels it; risk exits cannot be cancelled by entries.
Accounting and native risk policies reuse the existing exact portfolio primitives.
"""

from bisect import bisect_right
from decimal import Decimal as D, Inexact, localcontext
from fractions import Fraction

from candlelab.domain.errors import invalid
from candlelab.domain.execution_events import append_event
from candlelab.domain.execution_profile import ExecutionProfile
from candlelab.domain.indicators.runtime import bind_indicators
from candlelab.domain.numbers import MONEY_CONTEXT, NUMERIC_POLICY, wire
from candlelab.domain.observation import observe_candle
from candlelab.domain.orders import allocation_budget, slippage_price
from candlelab.domain.portfolio import Portfolio
from candlelab.domain.protected_engine import RiskState
from candlelab.domain.risk import percentage_stop_price, percentage_target_price
from candlelab.domain.secondary_signals import (
    SecondarySignalFilter,
    CONTRACT,
    FAST_CONTRACT,
    MODERN_CONTRACTS,
)
from candlelab.domain.strategies import resolve


# A higher-priority exit may replace a pending lower-priority exit, never the reverse.
EXIT_PRIORITY = {
    "END_LIQUIDATION": 1,
    "TAKE_PROFIT": 2,
    "PROTECTIVE_STOP": 3,
    "DAILY_LOSS_EXIT": 4,
}


def simulate_primary_execution(
    primary,
    rows,
    strategy_id,
    parameters,
    initial_cash,
    fee_rate,
    quantity_step,
    *,
    config,
    heartbeat=None,
    profile=None,
    end_policy="keep_open",
    apply_daily_risk=True,
    secondary_contract=CONTRACT,
):
    spec, p = resolve(strategy_id, parameters)
    if config.warmup_basis == "primary" and hasattr(p, "warmup_bars"):
        primary_ms = primary[0].close_time_ms - primary[0].open_time_ms + 1
        secondary_ms = rows[0].close_time_ms - rows[0].open_time_ms + 1
        # Input bounds apply to the user-specified primary count, not the derived count.
        # Do not mutate the original parameters persisted in the run snapshot.
        p = p.model_copy(update={"warmup_bars": p.warmup_bars * (primary_ms // secondary_ms)})
    strategy = spec.factory(p)
    modern = secondary_contract in MODERN_CONTRACTS
    fast = secondary_contract == FAST_CONTRACT
    if fast != config.execute_on_secondary:
        raise invalid("secondary_signals", "O relógio de execução diverge do contrato secundário.")
    if modern and hasattr(strategy, "configure_primary_execution"):
        strategy.configure_primary_execution()
    bind_indicators(strategy)
    strategy = SecondarySignalFilter(
        strategy,
        primary,
        config,
        execution_contract=secondary_contract,
        allow_additions=getattr(spec, "allows_position_additions", False),
    )
    options = ExecutionProfile.model_validate(profile) if profile is not None else None
    kinds = {
        "TV_BAR_UP_DOWN@1": "daily",
        "TV_GREEDY@1": "greedy",
        "TV_TECHNICAL_RATINGS@1": "ratings",
        "TV_TECHNICAL_RATINGS@2": "ratings",
    }
    native = kinds.get(strategy_id) if options is None else None
    risk = (
        RiskState(native, p)
        if native
        else (
            RiskState("daily", p)
            if strategy_id == "TV_BAR_UP_DOWN@1" and apply_daily_risk
            else None
        )
    )
    costs = options or (p if native else None)
    slip = D(costs.slippage_bps) / 10000 if costs else D(0)
    minimum = D(costs.min_notional) if costs else D(0)
    terminal = end_policy == "liquidate" or getattr(options or p, "end_policy", None) == "liquidate"
    execution_bars = rows if fast else primary
    opens = [c.open_time_ms for c in execution_bars]
    main_by_open = {c.open_time_ms: c for c in execution_bars}
    portfolio = Portfolio(initial_cash, fee_rate, quantity_step)
    events, indicators, equity, evaluations = [], [], [], []
    pending, entry = None, None
    observed = False

    def next_open(c):
        i = bisect_right(opens, c.close_time_ms)
        return opens[i] if i < len(opens) else execution_bars[-1].close_time_ms + 1

    def event(kind, side, c, at, **extra):
        return append_event(events, kind, side, c.open_time_ms, at, **extra)

    def skip(ticket, c, reason, at):
        event(
            "skipped",
            ticket["side"],
            c,
            at,
            signal_id=ticket["id"],
            reason=reason,
            order_type=ticket["order_type"],
            valid_open_time_ms=ticket["valid_open_time_ms"],
        )

    def signal(side, c, reason, order=None, priority=False, values=None, order_context=None):
        order = order or {}
        ticket = event(
            "signal",
            side,
            c,
            c.close_time_ms,
            reason=reason,
            order_type="STOP"
            if "trigger_price" in order
            else "LIMIT"
            if "limit_price" in order
            else "MARKET",
            valid_open_time_ms=next_open(c),
            **(
                {"trigger_price": wire(D(order["trigger_price"]))}
                if "trigger_price" in order
                else {}
            ),
        )
        return dict(
            ticket,
            order=order,
            priority=priority,
            entry_atr=(values or {}).get("atr"),
            order_context=order_context,
        )

    def execute(ticket, c):
        nonlocal entry
        side, order = ticket["side"], ticket["order"]
        reason = None
        if side == "BUY":
            reason = (
                risk.buy_block(portfolio)
                if risk
                else (
                    "POSITION_ALREADY_OPEN"
                    if portfolio.qty
                    and not (
                        getattr(spec, "allows_position_additions", False)
                        if modern
                        else strategy_id == "DCA@1"
                    )
                    else None
                )
            )
            if not reason and modern:
                reason = strategy.entry_block_at(c.open_time_ms)
            if not reason and native == "ratings" and ticket["entry_atr"] is None:
                reason = "INSUFFICIENT_ENTRY_ATR"
        elif not portfolio.qty:
            reason = "NO_POSITION"
        # Stop/limit conditions may only fill at this opening, never at an intrabar extremum.
        trigger = order.get("trigger_price")
        limit = order.get("limit_price")
        if not reason and order.get("maker"):
            raise invalid("secondary_signals", "Ordens maker exigem confirmação externa.")
        if not reason and trigger is not None:
            touched = c.open >= D(trigger) if side == "BUY" else c.open <= D(trigger)
            if not touched:
                reason = (
                    "SECONDARY_OPEN_TRIGGER_NOT_MET" if fast else "PRIMARY_OPEN_TRIGGER_NOT_MET"
                )
        price = slippage_price(c.open, slip, side)
        if not reason and limit is not None:
            allowed = price <= D(limit) if side == "BUY" else price >= D(limit)
            if not allowed:
                reason = "SECONDARY_OPEN_LIMIT_NOT_MET" if fast else "PRIMARY_OPEN_LIMIT_NOT_MET"
        if reason:
            skip(ticket, c, reason, c.open_time_ms)
            return

        def record(qty, effective, gross, fee):
            return event(
                "fill",
                side,
                c,
                c.open_time_ms,
                signal_id=ticket["id"],
                reason=ticket["reason"]
                if ticket["priority"]
                else "MARKET_ENTRY"
                if side == "BUY"
                else "SIGNAL_EXIT",
                price=wire(effective),
                quantity=wire(qty),
                gross=wire(gross),
                fee=wire(fee),
                order_type=ticket["order_type"],
                time_resolution="OPEN",
                execution_bar_open_time_ms=c.open_time_ms,
            )

        if side == "BUY":
            budget = (
                allocation_budget(portfolio.cash, options.allocation_pct)
                if options
                else (risk.budget(portfolio) if risk else portfolio.cash)
            )
            if order.get("installments") and options is None and risk is None:
                budget = min(Fraction(budget), Fraction(initial_cash) / order["installments"])
            first = not portfolio.qty
            reason = portfolio.buy(price, budget, minimum, record)
            if reason is None:
                if risk:
                    risk.bought(first, price, ticket["entry_atr"])
                entry = price
        else:
            reason = portfolio.sell(price, record)
            if reason is None:
                if risk:
                    risk.sold()
                entry = None
        if reason:
            skip(ticket, c, reason, c.open_time_ms)
        else:
            if modern:
                strategy.on_execution(
                    side,
                    price,
                    at_ms=c.open_time_ms,
                    order_context=ticket["order_context"],
                )
            else:
                strategy.on_fill(side, price)

    with localcontext(MONEY_CONTEXT) as ctx:
        ctx.traps[Inexact] = True
        for index, c in enumerate(rows, 1):
            if heartbeat and index % 100 == 0:
                heartbeat()
            if risk:
                risk.new_bar(c, portfolio)
            main = main_by_open.get(c.open_time_ms)
            if main is not None and pending:
                execute(pending, main)
                pending = None
            evaluation = strategy.on_close(c)
            observe_candle(index, c)
            observed |= evaluation.ready
            priority_reason = None
            stop, target = risk.levels(portfolio) if risk else (None, None)
            if options and entry is not None:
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
            if portfolio.qty:
                if stop is not None and c.low <= stop:
                    priority_reason = "PROTECTIVE_STOP"
                elif target is not None and c.high >= target:
                    priority_reason = "TAKE_PROFIT"
            if risk:
                risk.close_bar(c, portfolio)
                if risk.exit_pending and portfolio.qty:
                    priority_reason = "DAILY_LOSS_EXIT"
            # Explicit end liquidation follows the selected opening clock.
            # No artificial close fill or missing future open is manufactured.
            terminal_window = terminal and next_open(c) >= opens[-1]
            if terminal_window:
                if portfolio.qty and priority_reason is None:
                    priority_reason = "END_LIQUIDATION"
                elif not portfolio.qty and pending:
                    skip(
                        pending,
                        c,
                        "END_OF_SECONDARY_EXECUTION_WINDOW" if fast else "END_OF_EXECUTION_WINDOW",
                        c.close_time_ms,
                    )
                    pending = None
            raw_side = strategy.candidate_side
            if pending and not pending["priority"] and raw_side and raw_side != pending["side"]:
                skip(pending, c, "SIGNAL_CANCELLED_BY_OPPOSITE", c.close_time_ms)
                pending = None
            side = "SELL" if priority_reason else evaluation.side
            reason = priority_reason or evaluation.reason
            if priority_reason and pending:
                if not pending["priority"]:
                    skip(pending, c, "POSITION_CLOSED_BY_RISK", c.close_time_ms)
                    pending = None
                elif EXIT_PRIORITY[priority_reason] > EXIT_PRIORITY[pending["reason"]]:
                    skip(pending, c, "RISK_EXIT_REPLACED", c.close_time_ms)
                    pending = None
            if (
                side
                and (priority_reason or evaluation.ready)
                and not (terminal_window and side == "BUY")
            ):
                # Repeated risk conditions keep the original exit ticket.
                if not (pending and pending["priority"] and priority_reason):
                    ticket = signal(
                        side,
                        c,
                        reason,
                        None if priority_reason else evaluation.order,
                        bool(priority_reason),
                        evaluation.values,
                        None if priority_reason else evaluation.order_context,
                    )
                    if pending:
                        skip(
                            ticket,
                            c,
                            "PENDING_SECONDARY_ORDER" if fast else "PENDING_PRIMARY_ORDER",
                            c.close_time_ms,
                        )
                    else:
                        pending = ticket
            values = {**evaluation.values, **(risk.series(portfolio) if risk else {})}
            indicators.append(
                dict(
                    open_time_ms=c.open_time_ms,
                    values={k: wire(v) for k, v in values.items()},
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
            equity.append(dict(open_time_ms=c.open_time_ms, equity=wire(portfolio.mark(c.close))))
        if pending:
            skip(
                pending,
                rows[-1],
                "NO_FUTURE_SECONDARY_OPEN" if fast else "NO_FUTURE_PRIMARY_OPEN",
                rows[-1].close_time_ms,
            )
        ctx.traps[Inexact] = False
        summary = portfolio.summary(rows[-1].close)
    return dict(
        summary=summary,
        events=events,
        indicators=indicators,
        equity=equity,
        evaluations=evaluations,
        ledger=portfolio.ledger,
        diagnostics=[] if observed else ["INSUFFICIENT_WARMUP"],
        numeric_policy=NUMERIC_POLICY,
    )
