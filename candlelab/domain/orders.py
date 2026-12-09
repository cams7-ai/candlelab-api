"""Validated execution intent and pure sizing/limit-price policies.

The dictionary adapter preserves the existing strategy protocol. Unsupported
order types are rejected rather than silently behaving like market orders.
"""

from decimal import Decimal
from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, ValidationError, model_validator
from candlelab.domain.errors import invalid


class OrderIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    limit_price: Decimal | None = None
    installments: StrictInt | None = None
    maker: StrictBool = False
    arbitrage_direction: Literal["A_B", "B_A"] | None = None

    @model_validator(mode="after")
    def consistent(self):
        if self.limit_price is not None and (
            not self.limit_price.is_finite() or self.limit_price <= 0
        ):
            raise ValueError("Preço limite deve ser positivo e finito.")
        if self.installments is not None and not 1 <= self.installments <= 10000:
            raise ValueError("Parcelas devem estar em [1,10000].")
        if self.maker and self.limit_price is None:
            raise ValueError("Ordem passiva exige preço limite.")
        return self

    @classmethod
    def parse(cls, value):
        try:
            return cls.model_validate(value or {})
        except ValidationError as exc:
            raise invalid("order", str(exc)) from None

    def reference_price(self, candle, side):
        if self.limit_price is None:
            return candle.open
        if self.maker:
            return self.limit_price
        if side == "BUY":
            return None if candle.low > self.limit_price else min(candle.open, self.limit_price)
        return None if candle.high < self.limit_price else max(candle.open, self.limit_price)


def purchase_quantity(cash, initial_cash, price, fee_rate, step, installments=None):
    budget = (
        min(Fraction(cash), Fraction(initial_cash) / installments)
        if installments
        else Fraction(cash)
    )
    units = budget / (Fraction(price) * (1 + Fraction(fee_rate)) * Fraction(step))
    return stepped_quantity(units, step)



def stepped_quantity(units, step):
    return (units.numerator // units.denominator) * step


def floor_qty(budget, price, step):
    units = Fraction(budget) / Fraction(price) / Fraction(step)
    return stepped_quantity(units, step)


def slippage_price(price, slip, side):
    return price * (1 + slip if side == "BUY" else 1 - slip)


def allocation_budget(reference, percent):
    return reference * Decimal(percent) / 100
