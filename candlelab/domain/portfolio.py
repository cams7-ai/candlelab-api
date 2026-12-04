"""Exact cash/position ledger for the versioned report risk engine.

The historical engines are deliberately not migrated to this class.
"""

from decimal import Decimal as D
from fractions import Fraction

from candlelab.domain.errors import invalid
from candlelab.domain.numbers import wire
from candlelab.domain.orders import purchase_quantity


class Portfolio:
    def __init__(self, initial_cash, fee_rate, quantity_step):
        self.initial, self.cash, self.fee_rate, self.step = (
            initial_cash,
            initial_cash,
            fee_rate,
            quantity_step,
        )
        self.qty = self.cost = self.gross_cost = self.fees = self.realized = D(0)
        self.buys = self.sells = self.wins = self.entries = 0
        self.peak, self.drawdown = initial_cash, Fraction(0)
        self.ledger = [
            dict(
                seq=0,
                kind="INITIAL_BALANCE",
                cash_delta=wire(initial_cash),
                asset_delta="0",
                cash_after=wire(initial_cash),
                position_after="0",
                fee="0",
            )
        ]

    def buy(self, price, budget, min_notional, record):
        qty = purchase_quantity(
            min(self.cash, budget), self.initial, price, self.fee_rate, self.step
        )
        if not qty:
            return "ZERO_QUANTITY"
        gross = qty * price
        if gross < min_notional:
            return "MIN_NOTIONAL"
        fee = gross * self.fee_rate
        self.cash -= gross + fee
        self.qty += qty
        self.cost += gross + fee
        self.gross_cost += gross
        self.fees += fee
        self.buys += 1
        self.entries += 1
        self._check()
        fill = record(qty, price, gross, fee)
        self._row(fill, -(gross + fee), qty, fee)
        return None

    def sell(self, price, record):
        if not self.qty:
            return "NO_POSITION"
        qty = self.qty
        gross, fee = qty * price, qty * price * self.fee_rate
        pnl = gross - fee - self.cost
        self.cash += gross - fee
        self.fees += fee
        self.realized += pnl
        self.sells += 1
        self.wins += pnl > 0
        self.qty = self.cost = self.gross_cost = D(0)
        self.entries = 0
        self._check()
        fill = record(qty, price, gross, fee)
        self._row(fill, gross - fee, -qty, fee)
        return None

    def _row(self, fill, cash_delta, asset_delta, fee):
        self.ledger.append(
            dict(
                seq=len(self.ledger),
                kind="FILL",
                fill_id=fill["id"],
                signal_id=fill["signal_id"],
                cash_delta=wire(cash_delta),
                asset_delta=wire(asset_delta),
                fee=wire(fee),
                cash_after=wire(self.cash),
                position_after=wire(self.qty),
                cost_basis_after=wire(self.cost),
            )
        )

    def _check(self):
        if self.cash < 0 or self.qty < 0:
            raise invalid("financial", "Saldo inválido na simulação.")
        if self.cash > D("1e48") or self.qty > D("1e60"):
            raise invalid("financial", "Limite de magnitude financeira excedido.")

    def equity(self, price):
        value = self.cash + self.qty * price
        if value > D("1e48"):
            raise invalid("financial", "Patrimônio excede o limite de 10^48 USDT.")
        return value

    def mark(self, price):
        value = self.equity(price)
        self.peak = max(self.peak, value)
        self.drawdown = max(self.drawdown, Fraction(self.peak - value) / Fraction(self.peak))
        return value

    def summary(self, close):
        position_value = self.qty * close
        final = self.equity(close)
        unrealized = position_value - self.cost
        if final - self.initial != self.realized + unrealized:
            raise invalid("financial", "Falha de reconciliação patrimonial.")
        return dict(
            initial_cash=wire(self.initial),
            final_cash=wire(self.cash),
            final_position_qty=wire(self.qty),
            final_position_value=wire(position_value),
            initial_equity=wire(self.initial),
            final_equity=wire(final),
            total_fees=wire(self.fees),
            realized_pnl=wire(self.realized),
            unrealized_pnl=wire(unrealized),
            return_pct=wire((final - self.initial) / self.initial * 100),
            buy_fills=self.buys,
            sell_fills=self.sells,
            closed_trades=self.sells,
            win_rate_pct=wire(D(self.wins) / self.sells * 100) if self.sells else None,
            max_drawdown_pct=wire(D(self.drawdown.numerator) / D(self.drawdown.denominator) * 100),
        )
