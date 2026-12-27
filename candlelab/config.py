from pydantic import BaseModel, Field, model_validator
from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict

from candlelab.domain.candles import INTERVALS
from candlelab.domain.numbers import decimal_input


class Instrument(BaseModel):
    symbol: str
    base_asset: str
    quote_asset: str = "USDT"
    intervals: list[str] = ["1m", "3m", "5m", "15m", "30m", "1h"]
    quantity_step: str = "0.000001"
    version: str = "SIMULATED_STEP_V1"

    @model_validator(mode="after")
    def valid(self):
        if (
            self.quote_asset != "USDT"
            or self.symbol != self.base_asset + "USDT"
            or not self.base_asset.isalpha()
            or not self.base_asset.isupper()
            or not self.intervals
            or any(i not in INTERVALS for i in self.intervals)
            or decimal_input(self.quantity_step, "quantity_step") <= 0
        ):
            raise ValueError("Instrumento Spot USDT inválido.")
        return self


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CANDLELAB_", extra="ignore")
    mongo_uri: str = "mongodb://localhost:27017"
    mongo_database: str = "candlelab"
    redis_url: str = "redis://localhost:6379/0"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_progress_seconds: float = Field(default=5, ge=1, le=3600)
    cancel_check_seconds: float = Field(default=1, ge=0.1, le=60)
    analysis_cache_enabled: bool = True
    analysis_cache_max_bytes: int = Field(default=8 * 1024 * 1024, ge=1024, le=64 * 1024 * 1024)
    queue_redis_url: str = "redis://localhost:6380/0"
    queue_reconcile_seconds: float = Field(default=10, ge=1, le=60)
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    instruments: list[Instrument] = [
        Instrument(symbol="BTCUSDT", base_asset="BTC"),
        Instrument(symbol="ETHUSDT", base_asset="ETH"),
        Instrument(symbol="BNBUSDT", base_asset="BNB"),
        Instrument(symbol="SOLUSDT", base_asset="SOL"),
        Instrument(symbol="XRPUSDT", base_asset="XRP"),
    ]
    max_upload_bytes: int = Field(default=32 * 1024 * 1024, ge=1024, le=128 * 1024 * 1024)
    max_candles: int = Field(default=300_000, ge=1, le=1_000_000)
    batch_size: int = Field(default=500, ge=1, le=2000)
    cache_ttl: int = Field(default=300, ge=1)
    lease_seconds: int = Field(default=60, ge=3)
    poll_seconds: float = Field(default=1, ge=0.01)
    open_interest_replay_url: str | None = None
    open_interest_mock_url: str | None = None
    scalping_spot_mock_rest_url: str | None = None
    scalping_spot_mock_ws_url: str | None = None
    arbitrage_mock_rest_url: str | None = None
    arbitrage_mock_ws_url: str | None = None
    market_making_mock_rest_url: str | None = None
    market_making_mock_ws_url: str | None = None
    pairs_trading_mock_rest_url: str | None = None
    pairs_trading_mock_ws_url: str | None = None
    momentum_ranking_mock_rest_url: str | None = None
    momentum_ranking_mock_ws_url: str | None = None
    machine_learning_mock_rest_url: str | None = None
    machine_learning_mock_ws_url: str | None = None
    analyst_mock_url: str | None = None
    binance_timeout: float = Field(default=10, gt=0)
    binance_retries: int = Field(default=3, ge=0, le=5)
    max_retry_after: float = Field(default=30, ge=0, le=300)

    @model_validator(mode="after")
    def unique_symbols(self):
        if len({i.symbol for i in self.instruments}) != len(self.instruments):
            raise ValueError("Símbolos duplicados no catálogo.")
        return self

    def instrument(self, symbol, interval=None):
        from candlelab.domain.errors import invalid

        for item in self.instruments:
            if item.symbol == symbol.upper():
                if interval is not None and interval not in item.intervals:
                    raise invalid("interval", "Intervalo não disponível no catálogo.")
                return item
        raise invalid("symbol", "Símbolo não disponível no catálogo.")
