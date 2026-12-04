"""Typed external observations. Missing inputs never turn into invented OHLCV data."""

import json
from bisect import bisect_right
from decimal import Decimal as D
from typing import Annotated, Literal
from pydantic import Field, StrictInt, field_validator, model_validator
from candlelab.domain.strategy_types import Parameters
from candlelab.domain.errors import invalid
from .session_components import UniformClock

Stamp = Annotated[StrictInt, Field(ge=0, le=8640000000000000)]
Price = Annotated[str, Field(pattern=r"^(?:0|[1-9]\d*)(?:\.\d{1,12})?$", max_length=40)]
Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9]{2,30}$")]
JSON_EXTRA = {"contentMediaType": "application/json"}
TEXT_EXTRA = {"contentMediaType": "text/plain"}


def decimal_value(value, positive=False):
    if not D(0) <= D(value) <= D("1e12") or positive and not D(value):
        raise ValueError("Valor decimal fora dos limites positivos de 10^12.")
    return value


class BreadthAsset(Parameters):
    close: Price
    quote_volume: Price

    def model_post_init(self, context):
        decimal_value(self.close, True)
        decimal_value(self.quote_volume)


class BreadthRow(Parameters):
    open_time_ms: Stamp
    close_time_ms: Stamp
    assets: dict[Symbol, BreadthAsset] = Field(min_length=2, max_length=100)

    def model_post_init(self, context):
        if self.close_time_ms < self.open_time_ms:
            raise ValueError("Fechamento anterior à abertura.")


class OpenInterestRow(Parameters):
    observed_at_ms: Stamp
    quantity: Price
    value_usdt: Price

    def model_post_init(self, context):
        decimal_value(self.quantity)
        decimal_value(self.value_usdt)


class TargetRow(Parameters):
    published_at_ms: Stamp
    horizon_end_ms: Stamp
    symbol: Symbol
    currency: str = Field(default="USDT", pattern=r"^[A-Z]{2,10}$")
    low: Price
    mean: Price
    high: Price
    analyst_count: Annotated[StrictInt, Field(ge=1, le=100000)]
    provider: str = Field(min_length=1, max_length=200)
    source_url: str = Field(pattern=r"^https://[^\s]+$", max_length=2000)

    def model_post_init(self, context):
        for key in ("low", "mean", "high"):
            decimal_value(getattr(self, key), True)
        if not D(self.low) <= D(self.mean) <= D(self.high):
            raise ValueError("Exija low <= mean <= high.")
        if self.published_at_ms >= self.horizon_end_ms:
            raise ValueError("O horizonte deve terminar após a publicação.")


def snapshot_rows(raw, model, time_key):
    values = json.loads(raw)
    if not isinstance(values, list) or len(values) > 100000:
        raise ValueError("Use lista JSON com até 100000 observações.")
    rows = [model.model_validate(row) for row in values]
    times = [getattr(row, time_key) for row in rows]
    if any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError("Timestamps devem ser estritamente crescentes, sem duplicatas.")
    return rows


class SnapshotParameters(Parameters):
    source: str = Field(
        default="Snapshot fornecido pelo usuário",
        min_length=1,
        max_length=200,
        title="Origem declarada",
        json_schema_extra=TEXT_EXTRA,
    )
    snapshot_json: str = Field(
        default="[]",
        max_length=14000000,
        title="Observações externas (JSON)",
        json_schema_extra=JSON_EXTRA,
    )


class BreadthParameters(SnapshotParameters):
    universe_json: str = Field(
        default='["BTCUSDT","ETHUSDT","BNBUSDT","SOLUSDT","XRPUSDT"]',
        max_length=4000,
        title="Universo fixo (JSON)",
        json_schema_extra=JSON_EXTRA,
    )

    @field_validator("universe_json")
    @classmethod
    def universe(cls, value):
        from pydantic import TypeAdapter

        symbols = TypeAdapter(list[Symbol]).validate_python(json.loads(value))
        if (
            not 2 <= len(symbols) <= 100
            or len(set(symbols)) != len(symbols)
            or any(not symbol.endswith("USDT") for symbol in symbols)
        ):
            raise ValueError("Use 2 a 100 ativos distintos.")
        return json.dumps(symbols, separators=(",", ":"))

    @field_validator("snapshot_json")
    @classmethod
    def rows(cls, value):
        rows = snapshot_rows(value, BreadthRow, "open_time_ms")
        return json.dumps([r.model_dump() for r in rows], separators=(",", ":"), sort_keys=True)

    @model_validator(mode="after")
    def fixed_universe(self):
        symbols = set(json.loads(self.universe_json))
        if any(set(r["assets"]) != symbols for r in json.loads(self.snapshot_json)):
            raise ValueError("Cada observação deve conter exatamente o universo fixo declarado.")
        return self


class OpenInterestParameters(SnapshotParameters):
    contract_symbol: Symbol = Field(
        default="BTCUSDT", title="Contrato perpétuo USD-M", json_schema_extra=TEXT_EXTRA
    )

    @field_validator("snapshot_json")
    @classmethod
    def rows(cls, value):
        rows = snapshot_rows(value, OpenInterestRow, "observed_at_ms")
        return json.dumps([r.model_dump() for r in rows], separators=(",", ":"))


class TargetParameters(SnapshotParameters):
    snapshot_json: str = Field(
        default="[]",
        max_length=14000000,
        title="Consenso de analistas (JSON)",
        json_schema_extra={**JSON_EXTRA, "x-allow-empty": True},
        description="Lista vazia registra indisponibilidade. Projeções exigem fonte verificável, publicação e horizonte; não são estimadas dos candles.",
    )
    quote_currency: Literal["USD", "USDT"] = "USDT"

    @model_validator(mode="after")
    def uniform_currency(self):
        if any(row["currency"] != self.quote_currency for row in json.loads(self.snapshot_json)):
            raise ValueError("As projeções devem usar a moeda declarada, sem conversão implícita.")
        return self

    @field_validator("snapshot_json")
    @classmethod
    def rows(cls, value):
        rows = snapshot_rows(value, TargetRow, "published_at_ms")
        return json.dumps([r.model_dump() for r in rows], separators=(",", ":"))


def validate_external_coverage(indicator_id, p, candles, symbol):
    rows = json.loads(p.snapshot_json)
    if indicator_id.startswith("BREADTH_"):
        reference = {r["open_time_ms"]: r for r in rows}
        clock = UniformClock()
        count = 0
        for c in candles:
            clock.update(c)
            row = reference.get(c.open_time_ms)
            count += 1
            if row is None or row["close_time_ms"] != c.close_time_ms:
                raise invalid(
                    "snapshot_json",
                    "A amplitude exige uma observação sincronizada por candle, sem lacunas.",
                )
        if count != len(rows) or not rows:
            raise invalid(
                "snapshot_json",
                "A amplitude exige cobertura exata do dataset, sem timestamps extras.",
            )
    elif indicator_id == "OPEN_INTEREST@1":
        if p.contract_symbol != symbol:
            raise invalid(
                "contract_symbol",
                "O contrato deve corresponder ao ativo do dataset; Futures continua separado do Spot.",
            )
        if not rows:
            raise invalid(
                "snapshot_json", "Importe observações reais de interesse em aberto de derivativos."
            )
    elif indicator_id == "ANALYST_PRICE_TARGET@1":
        if any(r["symbol"] != symbol for r in rows):
            raise invalid("snapshot_json", "O consenso deve corresponder ao ativo do dataset.")


class Breadth:
    def __init__(self, p, kind):
        self.rows = {
            r.open_time_ms: r for r in snapshot_rows(p.snapshot_json, BreadthRow, "open_time_ms")
        }
        self.symbols = set(json.loads(p.universe_json))
        self.previous = None
        self.line = self.cvi = D(0)
        self.kind = kind
        self.clock = UniformClock()

    def update(self, c):
        self.clock.update(c)
        row = self.rows.get(c.open_time_ms)
        if row is None or row.close_time_ms != c.close_time_ms or set(row.assets) != self.symbols:
            raise invalid("snapshot_json", "Universo ausente ou não sincronizado.")
        advances = declines = unchanged = None
        up = down = None
        if self.previous is not None:
            advances = declines = unchanged = 0
            up = down = D(0)
            for symbol, asset in row.assets.items():
                difference = D(asset.close) - D(self.previous.assets[symbol].close)
                if difference > 0:
                    advances += 1
                    up += D(asset.quote_volume)
                elif difference < 0:
                    declines += 1
                    down += D(asset.quote_volume)
                else:
                    unchanged += 1
            self.line += advances - declines
            self.cvi += up - down
        self.previous = row
        value = (
            self.line
            if self.kind == "line"
            else self.cvi
            if self.kind == "cvi"
            else D(advances) / declines
            if declines
            else None
        )
        return dict(
            value=value,
            advances=None if advances is None else D(advances),
            declines=None if declines is None else D(declines),
            unchanged=None if unchanged is None else D(unchanged),
        )


class OpenInterest:
    def __init__(self, p):
        self.rows = snapshot_rows(p.snapshot_json, OpenInterestRow, "observed_at_ms")
        self.times = [r.observed_at_ms for r in self.rows]

    def update(self, c):
        i = bisect_right(self.times, c.close_time_ms) - 1
        if i < 0 or self.times[i] < c.open_time_ms:
            return dict(quantity=None, value_usdt=None, observed_at_ms=None)
        row = self.rows[i]
        return dict(
            quantity=D(row.quantity),
            value_usdt=D(row.value_usdt),
            observed_at_ms=D(row.observed_at_ms),
        )


class AnalystTargets:
    def __init__(self, p):
        self.rows = snapshot_rows(p.snapshot_json, TargetRow, "published_at_ms")
        self.times = [r.published_at_ms for r in self.rows]

    def update(self, c):
        i = bisect_right(self.times, c.close_time_ms) - 1
        empty = dict(
            low=None,
            mean=None,
            high=None,
            analyst_count=None,
            published_at_ms=None,
            horizon_end_ms=None,
        )
        if i < 0 or self.rows[i].horizon_end_ms < c.close_time_ms:
            return empty
        row = self.rows[i]
        return {key: D(getattr(row, key)) for key in empty}
