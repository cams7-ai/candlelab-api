"""Explicit next-bar stop contract. Historical OrderIntent remains unchanged."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, model_validator

from candlelab.domain.errors import invalid

STOP_ENGINE_VERSION = "CANDLELAB_ENGINE@3"
STOP_EXECUTION_POLICY = "NEXT_BAR_STOP_ALL_IN_KEEP_OPEN@1"
STOP_ORDER_CONTRACT = "STOP_NEXT_BAR@1"


class StopOrderIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    contract: Literal["STOP_NEXT_BAR@1"] = STOP_ORDER_CONTRACT
    trigger_price: Decimal
    opposing_trigger_price: Decimal | None = None
    valid_open_time_ms: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def positive_levels(self):
        for value in (self.trigger_price, self.opposing_trigger_price):
            if value is not None and (not value.is_finite() or value <= 0):
                raise ValueError("Gatilhos stop devem ser positivos e finitos.")
        return self

    @classmethod
    def parse(cls, value):
        try:
            return cls.model_validate(value)
        except (ValidationError, ValueError) as exc:
            raise invalid("order", str(exc)) from None

    @property
    def maker(self):
        return False

    @property
    def installments(self):
        return None

    def is_active(self, candle):
        return candle.open_time_ms == self.valid_open_time_ms

    def reference_price(self, candle, side):
        if side == "BUY":
            return (
                max(candle.open, self.trigger_price) if candle.high >= self.trigger_price else None
            )
        if side == "SELL":
            return (
                min(candle.open, self.trigger_price) if candle.low <= self.trigger_price else None
            )
        raise invalid("side", "Lado de ordem stop inválido.")

    def ambiguous_flat_entry(self, candle):
        return self.opposing_trigger_price is not None and candle.low <= self.opposing_trigger_price

    def event_fields(self):
        from candlelab.domain.numbers import wire

        result = {
            "order_type": self.contract,
            "trigger_price": wire(self.trigger_price),
            "valid_open_time_ms": self.valid_open_time_ms,
        }
        if self.opposing_trigger_price is not None:
            result["opposing_trigger_price"] = wire(self.opposing_trigger_price)
        return result
