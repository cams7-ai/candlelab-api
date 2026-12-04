"""Versioned market execution with daily gates, additions and bracket protection.

Protection priority is explicit and causal. Financial postings use the separate
exact ledger; risk references use Decimal50 and never change historical engines.
"""

from decimal import Decimal as D, Inexact, localcontext

from candlelab.domain.observation import observe, observe_candle
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import MONEY_CONTEXT, INDICATOR_CONTEXT, NUMERIC_POLICY, wire
from candlelab.domain.portfolio import Portfolio
from candlelab.domain.report_final_strategies import slippage_rate


class RiskState:
    def __init__(self, kind, parameters):
        self.kind, self.p = kind, parameters
        self.day = None
        self.daily_fills = 0
        self.blocked = self.exit_pending = False
        self.daily_peak = D(0)
        self.entry_price = self.entry_atr = self.peak_price = self.trailing = None

    def new_bar(self, c, portfolio):
        day = c.open_time_ms // 86400000
        if day != self.day:
            self.day, self.daily_fills, self.blocked = day, 0, False
            self.daily_peak = portfolio.equity(c.open)

    def levels(self, portfolio):
        if not portfolio.qty:
            return None, None
        with localcontext(INDICATOR_CONTEXT):
            if self.kind == "greedy":
                average = portfolio.gross_cost / portfolio.qty
                return average - D(self.p.tick) * self.p.stop_ticks, average + D(
                    self.p.tick
                ) * self.p.target_ticks
            if self.kind == "ratings":
                stop = self.entry_price - D(self.p.stop_atr) * self.entry_atr
                return max(stop, self.trailing) if self.trailing is not None else stop, None
        return None, None

    def buy_block(self, portfolio):
        if self.blocked:
            return "DAILY_LOSS_BLOCK"
        if self.kind == "greedy":
            if self.daily_fills >= self.p.max_daily_fills:
                return "DAILY_FILL_LIMIT"
            if portfolio.entries >= self.p.max_entries:
                return "MAX_POSITION_ENTRIES"
        elif portfolio.qty:
            return "POSITION_ALREADY_OPEN"
        return None

    def budget(self, portfolio):
        if self.kind == "greedy":
            return min(portfolio.cash, portfolio.initial * D(self.p.entry_budget_pct) / 100)
        return portfolio.cash * D(self.p.allocation_pct) / 100

    def bought(self, first, price, atr):
        self.daily_fills += 1
        if first:
            self.entry_price, self.entry_atr, self.peak_price, self.trailing = (
                price,
                atr,
                price,
                None,
            )

    def sold(self):
        self.daily_fills += 1
        self.entry_price = self.entry_atr = self.peak_price = self.trailing = None
        self.exit_pending = False

    def close_bar(self, c, portfolio):
        if portfolio.qty and self.kind == "ratings":
            with localcontext(INDICATOR_CONTEXT):
                self.peak_price = max(self.peak_price, c.high)
                if (
                    self.peak_price
                    >= self.entry_price + D(self.p.trail_activation_atr) * self.entry_atr
                ):
                    candidate = self.peak_price - D(self.p.trail_distance_atr) * self.entry_atr
                    self.trailing = (
                        candidate if self.trailing is None else max(self.trailing, candidate)
                    )
        equity = portfolio.equity(c.close)
        self.daily_peak = max(self.daily_peak, equity)
        self.exit_pending = False
        if self.kind == "daily" and equity <= self.daily_peak * (
            1 - D(self.p.daily_loss_pct) / 100
        ):
            self.blocked, self.exit_pending = True, bool(portfolio.qty)

    def series(self, portfolio):
        stop, target = self.levels(portfolio)
        if self.kind == "daily":
            return dict(daily_peak=self.daily_peak, daily_blocked=D(self.blocked))
        if self.kind == "greedy":
            with localcontext(INDICATOR_CONTEXT):
                avg = portfolio.gross_cost / portfolio.qty if portfolio.qty else None
            return dict(
                entry_count=D(portfolio.entries),
                average_entry=avg,
                protective_stop=stop,
                take_profit=target,
                daily_fills=D(self.daily_fills),
            )
        return dict(entry_atr=self.entry_atr, protective_stop=stop, trailing_stop=self.trailing)


def simulate_protected(
    candles, strategy_id, strategy, initial_cash, fee_rate, quantity_step, heartbeat=None
):
    p = strategy.p
    kind = {
        "TV_BAR_UP_DOWN@1": "daily",
        "TV_GREEDY@1": "greedy",
        "TV_TECHNICAL_RATINGS@1": "ratings",
        "TV_TECHNICAL_RATINGS@2": "ratings",
    }[strategy_id]
    portfolio, risk = Portfolio(initial_cash, fee_rate, quantity_step), RiskState(kind, p)
    events, indicators, equity, evaluations = [], [], [], []
    pending, last = None, None
    protection = {}
    observed_ready = False
    slip = slippage_rate(p)

    def event(kind, side, candle, at, **extra):
        item = dict(
            id=f"event-{len(events) + 1}",
            seq=len(events) + 1,
            kind=kind,
            side=side,
            open_time_ms=candle.open_time_ms,
            occurred_at_ms=at,
            **extra,
        )
        events.append(item)
        return item

    def skip(signal, c, reason, at=None):
        return event(
            "skipped",
            signal["side"],
            c,
            c.open_time_ms if at is None else at,
            signal_id=signal["id"],
            reason=reason,
            order_type=signal["order_type"],
            **({"trigger_price": signal["trigger_price"]} if "trigger_price" in signal else {}),
        )

    def clear_protection(c, at, reason):
        for old in protection.values():
            skip(old, c, reason, at)
        protection.clear()

    def sync_protection(c, at, valid_from, target_from=None):
        levels = risk.levels(portfolio)
        for name, level, contract in (
            ("stop", levels[0], "PROTECTIVE_STOP@1"),
            ("target", levels[1], "TAKE_PROFIT@1"),
        ):
            level = level if level is not None and level > 0 else None
            old = protection.get(name)
            if old and (level is None or D(old["trigger_price"]) != level):
                skip(old, c, "PROTECTION_REPLACED", at)
                del protection[name]
                old = None
            if level is not None and old is None:
                protection[name] = event(
                    "signal",
                    "SELL",
                    c,
                    at,
                    reason="PROTECTION_ARMED",
                    order_type=contract,
                    trigger_price=wire(level),
                    valid_open_time_ms=(
                        target_from if name == "target" and target_from is not None else valid_from
                    ),
                )

    def sell(c, base, signal, reason, resolution):
        price = base * (1 - slip)
        at = c.open_time_ms if resolution == "OPEN" else c.close_time_ms

        def record(qty, effective, gross, fee):
            return event(
                "fill",
                "SELL",
                c,
                at,
                signal_id=signal["id"],
                reason=reason,
                price=wire(effective),
                quantity=wire(qty),
                gross=wire(gross),
                fee=wire(fee),
                order_type=signal["order_type"],
                time_resolution=resolution,
                **({"trigger_price": signal["trigger_price"]} if "trigger_price" in signal else {}),
            )

        portfolio.sell(price, record)
        # The fulfilled ticket gets a fill, not a second cancellation outcome.
        for name, ticket in list(protection.items()):
            if ticket["id"] == signal["id"]:
                del protection[name]
        clear_protection(c, at, "POSITION_CLOSED")
        risk.sold()
        strategy.on_fill("SELL", price)

    with localcontext(MONEY_CONTEXT) as context:
        context.traps[Inexact] = True
        for count, c in enumerate(candles, 1):
            last = c
            if heartbeat and count % 100 == 0:
                heartbeat()
            risk.new_bar(c, portfolio)
            exited = False
            pending_active = pending is not None and pending["valid_open_time_ms"] == c.open_time_ms
            if pending and not pending_active:
                skip(pending, c, "MARKET_ORDER_EXPIRED")
                pending = None
            scheduled = portfolio.qty and (
                risk.exit_pending or (pending_active and pending["side"] == "SELL")
            )
            stop_ticket, target_ticket = protection.get("stop"), protection.get("target")
            stop = (
                D(stop_ticket["trigger_price"])
                if stop_ticket and stop_ticket["valid_open_time_ms"] <= c.open_time_ms
                else None
            )
            target = (
                D(target_ticket["trigger_price"])
                if target_ticket and target_ticket["valid_open_time_ms"] <= c.open_time_ms
                else None
            )
            stop_hit = portfolio.qty and stop is not None and c.low <= stop
            target_hit = portfolio.qty and target is not None and c.high >= target
            if portfolio.qty:
                if stop_hit and c.open <= stop:
                    sell(c, c.open, stop_ticket, "PROTECTIVE_STOP_GAP", "OPEN")
                    exited = True
                elif scheduled:
                    if pending_active and pending["side"] == "SELL":
                        ticket, pending = pending, None
                    else:
                        ticket = event(
                            "signal",
                            "SELL",
                            c,
                            c.open_time_ms,
                            reason="DAILY_LOSS_EXIT",
                            order_type="REPORT_MARKET_RISK@1",
                        )
                    sell(
                        c,
                        c.open,
                        ticket,
                        "DAILY_LOSS_EXIT" if risk.exit_pending else "SIGNAL_EXIT",
                        "OPEN",
                    )
                    exited = True
                elif stop_hit:
                    sell(
                        c,
                        stop,
                        stop_ticket,
                        "STOP_AND_TARGET_STOP_FIRST" if target_hit else "PROTECTIVE_STOP",
                        "INTRABAR_UNKNOWN",
                    )
                    exited = True
                elif target_hit:
                    sell(
                        c,
                        max(c.open, target),
                        target_ticket,
                        "TAKE_PROFIT",
                        "OPEN" if c.open >= target else "INTRABAR_UNKNOWN",
                    )
                    exited = True
            if exited and pending:
                skip(pending, c, "POSITION_CLOSED_BY_RISK")
                pending = None
            if not exited and pending:
                if pending["side"] == "SELL":
                    skip(pending, c, "NO_POSITION")
                else:
                    reason = risk.buy_block(portfolio)
                    if reason is None and kind == "ratings" and pending["entry_atr"] is None:
                        reason = "INSUFFICIENT_ENTRY_ATR"
                    price = c.open * (1 + slip)
                    if reason is None:
                        first = not portfolio.qty

                        def record(qty, effective, gross, fee):
                            return event(
                                "fill",
                                "BUY",
                                c,
                                c.open_time_ms,
                                signal_id=pending["id"],
                                reason="MARKET_ENTRY",
                                price=wire(effective),
                                quantity=wire(qty),
                                gross=wire(gross),
                                fee=wire(fee),
                                order_type="REPORT_MARKET_RISK@1",
                                time_resolution="OPEN",
                            )

                        reason = portfolio.buy(
                            price, risk.budget(portfolio), D(p.min_notional), record
                        )
                        if reason is None:
                            risk.bought(first, price, pending.get("entry_atr"))
                            strategy.on_fill("BUY", price)
                            # Adverse stop is active after this entry; a new favorable
                            # target cannot be assumed to have executed before entry.
                            sync_protection(
                                c, c.open_time_ms, c.open_time_ms, target_from=c.close_time_ms + 1
                            )
                            stop_ticket = protection.get("stop")
                            stop = D(stop_ticket["trigger_price"]) if stop_ticket else None
                            if stop is not None and c.low <= stop:
                                sell(
                                    c,
                                    min(c.open, stop),
                                    stop_ticket,
                                    "ADVERSE_STOP_ON_ENTRY_BAR",
                                    "INTRABAR_UNKNOWN",
                                )
                                exited = True
                    if reason is not None:
                        skip(pending, c, reason)
                pending = None
            evaluation = strategy.on_close(c)
            observe_candle(count, c)
            observed_ready |= evaluation.ready
            risk.close_bar(c, portfolio)
            sync_protection(c, c.close_time_ms, c.close_time_ms + 1)
            values = {**evaluation.values, **risk.series(portfolio)}
            indicators.append(
                dict(open_time_ms=c.open_time_ms, values={k: wire(v) for k, v in values.items()})
            )
            side = "SELL" if risk.exit_pending else evaluation.side
            reason = "DAILY_LOSS_EXIT" if risk.exit_pending else evaluation.reason
            evaluations.append(
                dict(
                    open_time_ms=c.open_time_ms,
                    occurred_at_ms=c.close_time_ms,
                    ready=evaluation.ready,
                    reason=reason,
                    side=side,
                )
            )
            if side:
                observe("signal", side=side, reason=reason, open_time_ms=c.open_time_ms)
                pending = event(
                    "signal",
                    side,
                    c,
                    c.close_time_ms,
                    reason=reason,
                    order_type="REPORT_MARKET_RISK@1",
                    valid_open_time_ms=c.close_time_ms + 1,
                )
                pending = {**pending, "entry_atr": evaluation.values.get("atr")}
                evaluations[-1]["signal_id"] = pending["id"]
            equity.append(dict(open_time_ms=c.open_time_ms, equity=wire(portfolio.mark(c.close))))
        if last is None:
            raise invalid("dataset", "Dataset vazio.")
        if p.end_policy == "liquidate" and portfolio.qty:
            ticket = event(
                "signal",
                "SELL",
                last,
                last.close_time_ms,
                reason="END_OF_DATASET",
                order_type="REPORT_MARKET_RISK@1",
            )
            sell(last, last.close, ticket, "END_OF_DATASET", "CLOSE")
            equity[-1]["equity"] = wire(portfolio.mark(last.close))
            indicators[-1]["values"].update({k: wire(v) for k, v in risk.series(portfolio).items()})
        if pending:
            skip(pending, last, "NO_FUTURE_BAR", last.close_time_ms)
        clear_protection(last, last.close_time_ms, "NO_FUTURE_BAR")
        context.traps[Inexact] = False
        summary = portfolio.summary(last.close)
    return dict(
        summary=summary,
        indicators=indicators,
        equity=equity,
        events=sorted(events, key=lambda e: (e["open_time_ms"], e["seq"])),
        ledger=portfolio.ledger,
        evaluations=evaluations,
        diagnostics=[] if observed_ready else ["INSUFFICIENT_WARMUP"],
        numeric_policy=NUMERIC_POLICY,
    )
