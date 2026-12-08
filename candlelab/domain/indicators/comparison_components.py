"""Explicit synchronized close snapshots; no network, fill or future observations."""

from .kernels import percentage_change

import json
from collections import deque
from decimal import Decimal as D
from typing import Annotated, Literal
from pydantic import Field, StrictInt, field_validator
from candlelab.domain.errors import invalid
from candlelab.domain.strategy_types import Parameters
from .session_components import UniformClock
from .kernels import (
    center_values,
    sum_squares,
    sum_products,
    correlation_denominator,
    bounded_correlation,
)


class ComparisonClose(Parameters):
    open_time_ms: Annotated[StrictInt, Field(ge=0, le=8640000000000000)]
    close_time_ms: Annotated[StrictInt, Field(ge=0, le=8640000000000000)]
    close: str = Field(pattern=r"^(?:0|[1-9]\d*)(?:\.\d{1,12})?$", max_length=40)

    def model_post_init(self, context):
        if not D(0) < D(self.close) <= D("1000000000000"):
            raise ValueError("O fechamento de comparação deve estar em (0, 10^12].")
        if self.close_time_ms < self.open_time_ms:
            raise ValueError("Exija fechamento temporal >= abertura.")


def comparison_rows(value):
    raw = json.loads(value)
    if not isinstance(raw, list) or len(raw) > 100000:
        raise ValueError("Forneça uma lista JSON com até 100000 fechamentos.")
    rows = [ComparisonClose.model_validate(row) for row in raw]
    if any(a.open_time_ms >= b.open_time_ms for a, b in zip(rows, rows[1:])):
        raise ValueError("Fechamentos devem ter aberturas estritamente crescentes, sem duplicatas.")
    return {row.open_time_ms: row for row in rows}


class CorrelationParameters(Parameters):
    period: Annotated[StrictInt, Field(ge=2, le=10000)] = 30
    returns_lag: Annotated[StrictInt, Field(ge=1, le=10000)] = 1
    comparison_symbol: str = Field(
        default="ETHUSDT",
        pattern=r"^[A-Z0-9]{2,30}$",
        title="Ativo de comparação",
        json_schema_extra={"contentMediaType": "text/plain"},
    )
    comparison_json: str = Field(
        default="[]",
        max_length=14000000,
        title="Fechamentos de comparação (JSON)",
        json_schema_extra={"contentMediaType": "application/json"},
        description="Lista de open_time_ms, close_time_ms e close decimal em string; uma observação por candle do dataset. Snapshot explícito, sem busca automática.",
    )

    @field_validator("comparison_json")
    @classmethod
    def validate_snapshot(cls, value):
        try:
            rows = comparison_rows(value)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"comparison_json: {exc}") from None
        return json.dumps([row.model_dump() for row in rows.values()], separators=(",", ":"))


def validate_comparison_coverage(parameters, candles):
    """Before queuing: require identical opening and closing times, no extras."""
    rows = comparison_rows(parameters.comparison_json)
    count, clock = 0, UniformClock()
    for candle in candles:
        clock.update(candle)
        row = rows.get(candle.open_time_ms)
        if row is None or row.close_time_ms != candle.close_time_ms:
            raise invalid(
                "comparison_json",
                "Forneça exatamente os horários de abertura e fechamento de cada candle do dataset, sem lacunas.",
            )
        count += 1
    if not count or count != len(rows):
        raise invalid(
            "comparison_json",
            "O snapshot deve conter exatamente uma observação por candle, sem timestamps extras.",
        )


class CorrelationVariants(CorrelationParameters):
    mode: Literal["returns", "prices"] = "returns"


class ReturnCorrelation:
    def __init__(self, p):
        self.mode = getattr(p, "mode", "returns")
        self.rows = comparison_rows(p.comparison_json)
        self.previous = deque(maxlen=p.returns_lag)
        self.pairs = deque(maxlen=p.period)
        self.lag, self.period, self.clock = p.returns_lag, p.period, UniformClock()

    def update(self, candle):
        self.clock.update(candle)
        row = self.rows.get(candle.open_time_ms)
        if row is None or row.close_time_ms != candle.close_time_ms:
            raise invalid(
                "comparison_json",
                "Fechamento de comparação ausente ou não sincronizado com o candle.",
            )
        close = D(row.close)
        if self.mode == "prices":
            self.pairs.append((candle.close, close))
        elif len(self.previous) == self.lag:
            base, comparison = self.previous[0]
            self.pairs.append(
                (
                    percentage_change(candle.close, base, factor_first=False),
                    percentage_change(close, comparison, factor_first=False),
                )
            )
        self.previous.append((candle.close, close))
        if len(self.pairs) < self.period:
            return {"value": None}
        # Two-pass centered Decimal sums avoid cancellation in E[x²] - E[x]².
        mean_a = sum(a for a, _ in self.pairs) / self.period
        mean_b = sum(b for _, b in self.pairs) / self.period
        centered_a = center_values((a for a, _ in self.pairs), mean_a)
        centered_b = center_values((b for _, b in self.pairs), mean_b)
        variance_a = sum_squares(centered_a, power=True)
        variance_b = sum_squares(centered_b, power=True)
        if not variance_a or not variance_b:
            return {"value": None}
        covariance = sum_products(centered_a, centered_b)
        denominator = correlation_denominator(variance_a, variance_b)
        return {"value": bounded_correlation(covariance, denominator, outer_min=True)}
