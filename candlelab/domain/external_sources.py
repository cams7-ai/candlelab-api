"""Immutable external observations, separate from Spot OHLCV datasets."""

import json
from typing import Annotated, Literal

from pydantic import Field, StrictInt, field_validator, model_validator

from candlelab.domain.strategy_types import Parameters
from candlelab.domain.tutorial_data import rows_from_json
from candlelab.domain.indicators.external_snapshots import (
    OpenInterestParameters,
    TargetParameters,
)


class ExternalSourceRequest(Parameters):
    indicator_id: Literal[
        "OPEN_INTEREST@1",
        "ANALYST_PRICE_TARGET@1",
        "SCALPING@1",
        "ARBITRAGE@1",
        "MARKET_MAKING@1",
        "PAIRS_TRADING@1",
        "MACHINE_LEARNING@1",
        "MOMENTUM_RANKING@2",
    ]
    symbol: str = Field(pattern=r"^[A-Z0-9]{2,30}$")
    currency: Literal["USD", "USDT"] | None = None
    name: str = Field(min_length=1, max_length=200)
    source: str = Field(min_length=1, max_length=200)
    snapshot_json: str = Field(max_length=14_000_000)

    @field_validator("name", "source")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Informe um texto não vazio.")
        return value.strip()

    @model_validator(mode="after")
    def validate_snapshot(self):
        if self.indicator_id == "OPEN_INTEREST@1":
            if self.currency not in (None, "USDT"):
                raise ValueError("Open Interest USD-M usa valor em USDT.")
            self.currency = None
            p = OpenInterestParameters(
                contract_symbol=self.symbol,
                source=self.source,
                snapshot_json=self.snapshot_json,
            )
            if not json.loads(p.snapshot_json):
                raise ValueError("Importe observações reais de Open Interest.")
        elif self.indicator_id in (
            "SCALPING@1",
            "ARBITRAGE@1",
            "MARKET_MAKING@1",
            "PAIRS_TRADING@1",
            "MACHINE_LEARNING@1",
            "MOMENTUM_RANKING@2",
        ):
            if len(self.snapshot_json.encode("utf-8")) > 8 * 1024 * 1024:
                raise ValueError("Arquivo auxiliar excede 8 MiB.")
            if self.indicator_id in ("PAIRS_TRADING@1", "MOMENTUM_RANKING@2") and (
                self.symbol != "BTCUSDT" or self.currency not in (None, "USDT")
            ):
                raise ValueError("A fonte relativa exige BTCUSDT em USDT.")
            rows = rows_from_json(self.snapshot_json, self.indicator_id.split("@")[0])
            if self.indicator_id == "MACHINE_LEARNING@1" and any(
                not row["model_id"].strip() for row in rows.values()
            ):
                raise ValueError("Informe a identificação do modelo em todas as previsões.")
            self.currency = self.currency or "USDT"
            self.snapshot_json = json.dumps(list(rows.values()))
            return self
        else:
            self.currency = self.currency or "USDT"
            p = TargetParameters(
                quote_currency=self.currency,
                source=self.source,
                snapshot_json=self.snapshot_json,
            )
            if any(row["symbol"] != self.symbol for row in json.loads(p.snapshot_json)):
                raise ValueError("O consenso deve corresponder ao ativo declarado.")
        self.snapshot_json = p.snapshot_json
        return self


class OpenInterestAcquisition(Parameters):
    mode: Literal["official", "replay"] = "official"
    symbol: str = Field(pattern=r"^[A-Z0-9]{2,30}$")
    period: Literal["5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d"] = "5m"
    start_time_ms: Annotated[StrictInt, Field(ge=0, le=8640000000000000)]
    end_time_ms: Annotated[StrictInt, Field(ge=0, le=8640000000000000)]

    @model_validator(mode="after")
    def ordered(self):
        if self.start_time_ms > self.end_time_ms:
            raise ValueError("O início deve ser anterior ou igual ao fim.")
        return self


class AnalystMockRequest(Parameters):
    dataset_id: str = Field(min_length=1, max_length=128)
    currency: Literal["USD", "USDT"] = "USDT"


class OpenInterestMockRequest(Parameters):
    dataset_id: str = Field(min_length=1, max_length=128)


class ScalpingAcquisition(Parameters):
    dataset_id: str = Field(min_length=1, max_length=128)
    mode: Literal["official", "mock"] = "official"


class SpotCollectionRequest(Parameters):
    symbol: str = Field(pattern=r"^[A-Z0-9]{2,30}$")
    mode: Literal["official", "mock"] = "official"
    duration_seconds: Annotated[StrictInt, Field(ge=120, le=3600)] = 180


class SpotCollectionStop(Parameters):
    symbol: str = Field(pattern=r"^[A-Z0-9]{2,30}$")
    mode: Literal["official", "mock"] = "official"


class MarketMakingAcquisition(Parameters):
    dataset_id: str = Field(min_length=1, max_length=128)


class PairsTradingAcquisition(Parameters):
    dataset_id: str = Field(min_length=1, max_length=128)


class MachineLearningAcquisition(Parameters):
    dataset_id: str = Field(min_length=1, max_length=128)


class MomentumRankingAcquisition(Parameters):
    dataset_id: str = Field(min_length=1, max_length=128)
    roc_period: Annotated[StrictInt, Field(ge=1, le=10000)] = 5
    liquidity_period: Annotated[StrictInt, Field(ge=1, le=10000)] = 20
