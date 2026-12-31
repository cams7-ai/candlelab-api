from candlelab.domain.candles import MAX_TIME_MS
from candlelab.domain.execution_profile import ExecutionProfile
from candlelab.domain.secondary_signals import SecondarySignals
from candlelab.domain.series import SeriesDescriptor
import re
from datetime import datetime, timezone
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from candlelab.domain.numbers import DECIMAL_PATTERN, decimal_input, wire
from candlelab.domain.dataset_names import dataset_name

DecimalString = Annotated[str, Field(pattern=DECIMAL_PATTERN)]
Timestamp = Annotated[int, Field(ge=0)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BinanceRequest(Input):
    symbol: str = Field(min_length=1, max_length=30)
    interval: str = Field(min_length=1, max_length=10)
    startTime: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
    endTime: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
    limit: Annotated[StrictInt, Field(ge=1, le=1000)] | None = None

    @field_validator("symbol")
    @classmethod
    def uppercase(cls, value):
        return value.upper()

    @field_validator("startTime", "endTime")
    @classmethod
    def date(cls, value):
        if value is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
                raise ValueError("Use YYYY-MM-DDTHH:mm:ssZ.")
            dt = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if dt.year < 1970:
                raise ValueError("Data anterior à época Unix.")
        return value

    @model_validator(mode="after")
    def ordered(self):
        if (
            self.startTime is not None
            and self.endTime is not None
            and self.startTime > self.endTime
        ):
            raise ValueError("Exija startTime <= endTime.")
        return self


class VisualSourceRequest(Input):
    dataset_id: str = Field(min_length=1, max_length=128)
    reused: bool | None = None


class SessionRequest(Input):
    name: str = Field(min_length=1, max_length=200)
    dataset_id: str = Field(min_length=1, max_length=128)
    visual_dataset_id: str | None = Field(default=None, min_length=1, max_length=128)
    initial_cash: DecimalString
    fee_rate: DecimalString

    @field_validator("initial_cash", "fee_rate")
    @classmethod
    def financial(cls, value, info):
        d = decimal_input(value, info.field_name)
        if (info.field_name == "initial_cash" and d <= 0) or (
            info.field_name == "fee_rate" and not 0 <= d < 1
        ):
            raise ValueError("Caixa deve ser positivo e taxa deve estar em [0,1).")
        return wire(d)


class TimeWindowRequest(Input):
    name: str = Field(min_length=1, max_length=200)
    start_time_ms: Annotated[StrictInt, Field(ge=0, le=MAX_TIME_MS)]
    end_time_ms: Annotated[StrictInt, Field(ge=0, le=MAX_TIME_MS)]

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Informe um nome para a janela.")
        return value

    @model_validator(mode="after")
    def ordered(self):
        if self.start_time_ms > self.end_time_ms:
            raise ValueError("O fim deve ser igual ou posterior ao início.")
        return self


class SessionTimeWindow(TimeWindowRequest):
    id: str
    session_id: str
    created_at: str


class RunRequest(Input):
    secondary_signals: SecondarySignals | None = None
    execution: ExecutionProfile | None = None
    auxiliary_filename: str | None = Field(default=None, min_length=1, max_length=255)
    strategy_id: str | None = Field(default=None, min_length=1, max_length=100)
    combination_id: str | None = Field(default=None, min_length=1, max_length=100)
    parameters: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def selection(self):
        if bool(self.strategy_id) == bool(self.combination_id):
            raise ValueError("Selecione estratégia ou combinação, exclusivamente.")
        if self.combination_id and (self.parameters or self.auxiliary_filename):
            raise ValueError("Combinação salva usa seus próprios parâmetros e dados auxiliares.")
        return self


class ErrorValue(BaseModel):
    code: str
    message: str
    details: list[Any]


class ErrorResponse(BaseModel):
    error: ErrorValue


class Dataset(BaseModel):
    id: str
    name: str
    source: Literal["BINANCE_SPOT"]
    symbol: str
    interval: str
    base_asset: str
    quote_asset: str
    display_symbol: str
    candle_count: int
    first_open_time_ms: Timestamp
    last_open_time_ms: Timestamp
    content_hash: str
    imported_at: str

    @model_validator(mode="before")
    @classmethod
    def legacy_name(cls, data):
        if isinstance(data, dict) and not data.get("name"):
            data = {
                **data,
                "name": dataset_name(
                    data["symbol"],
                    data["interval"],
                    data["first_open_time_ms"],
                    data["last_open_time_ms"],
                ),
            }
        return data


class DatasetCatalogEntry(Dataset):
    secondary_source_ids: list[str] | None = None
    is_secondary: bool | None = None


class CandleResponse(BaseModel):
    open_time_ms: Timestamp
    close_time_ms: Timestamp
    open: DecimalString
    high: DecimalString
    low: DecimalString
    close: DecimalString
    base_volume: DecimalString


class Session(SessionRequest):
    id: str


class Summary(BaseModel):
    initial_cash: DecimalString
    final_cash: DecimalString
    final_position_qty: DecimalString
    final_position_value: DecimalString
    initial_equity: DecimalString
    final_equity: DecimalString
    total_fees: DecimalString
    realized_pnl: DecimalString
    unrealized_pnl: DecimalString
    return_pct: DecimalString
    buy_fills: int
    sell_fills: int
    closed_trades: int
    win_rate_pct: DecimalString | None
    max_drawdown_pct: DecimalString
    max_drawdown_primary_pct: DecimalString | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class RunMetrics(BaseModel):
    prepare_seconds: float = Field(default=0, ge=0)
    read_seconds: float = Field(default=0, ge=0)
    compute_seconds: float = Field(default=0, ge=0)
    write_seconds: float = Field(default=0, ge=0)
    cache_seconds: float = Field(default=0, ge=0)
    total_seconds: float = Field(default=0, ge=0)
    cpu_seconds: float = Field(default=0, ge=0)
    queue_wait_seconds: float = Field(default=0, ge=0)
    worker_peak_rss_mb: float = Field(default=0, ge=0)
    candles_read: int = Field(default=0, ge=0)
    intrabars_read: int = Field(default=0, ge=0)
    analysis_cache_hit: bool = False


class WorkerQueueStats(BaseModel):
    counts: dict[str, int]
    expired_leases: int
    active_workers: int
    oldest_queued_seconds: float
    average_completed_metrics: dict[str, float | None]


class Run(BaseModel):
    kind: Literal["backtest", "analysis"] = "backtest"
    series_metadata: dict[str, SeriesDescriptor] = {}
    combination_snapshot: dict[str, Any] | None = None
    auxiliary_filename: str | None = None
    id: str
    session_id: str
    strategy_id: str
    parameters: dict[str, Any]
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    created_at: str | None = None
    started_at: str | None = None
    first_started_at: str | None = None
    completed_at: str | None = None
    cancelled_at: str | None = None
    worker_id: str | None = None
    attempts: int = 0
    processed_candles: int = 0
    metrics: RunMetrics | None = None
    summary: Summary | None
    error: ErrorResponse | None
    policy: dict[str, str]
    dataset_snapshot: dict[str, str]
    diagnostics: list[str] = []


class IndicatorPoint(BaseModel):
    open_time_ms: Timestamp
    values: dict[str, DecimalString | None]


class EquityPoint(BaseModel):
    open_time_ms: Timestamp
    equity: DecimalString


class EventPoint(BaseModel):
    id: str
    seq: int
    kind: Literal["signal", "fill", "skipped"]
    side: Literal["BUY", "SELL"]
    open_time_ms: Timestamp
    occurred_at_ms: Timestamp
    asset: str | None = None
    signal_id: str | None = None
    price: DecimalString | None = None
    quantity: DecimalString | None = None
    fee: DecimalString | None = None
    gross: DecimalString | None = None
    reason: str | None = None
    order_type: (
        Literal[
            "STOP_NEXT_BAR@1",
            "REPORT_MARKET_RISK@1",
            "PROTECTIVE_STOP@1",
            "TAKE_PROFIT@1",
            "MARKET",
            "MARKET_CLOSE",
            "STOP",
            "LIMIT",
            "PROTECTIVE_STOP",
            "TAKE_PROFIT",
        ]
        | None
    ) = Field(default=None, exclude_if=lambda v: v is None)
    trigger_price: DecimalString | None = Field(default=None, exclude_if=lambda v: v is None)
    opposing_trigger_price: DecimalString | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    valid_open_time_ms: Timestamp | None = Field(default=None, exclude_if=lambda v: v is None)
    time_resolution: Literal["OPEN", "INTRABAR_UNKNOWN", "CLOSE", "BAR", "1m"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    execution_bar_open_time_ms: Timestamp | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None


class InstrumentResponse(BaseModel):
    symbol: str
    base_asset: str
    quote_asset: str
    intervals: list[str]
    display_symbol: str


class StrategyResponse(BaseModel):
    composition_role: Literal["signal", "filter", "exit"] = "signal"
    components: list[dict[str, Any]] = []
    combinable: bool = False
    category: Literal["legacy", "individual", "combination"] = "legacy"
    rules: str = ""
    limitations: str = ""
    required_data: list[str] = []
    id: str
    name: str
    parameters_schema: dict[str, Any]
    defaults: dict[str, Any]


class AcquisitionLimits(BaseModel):
    max_candles: int
    max_per_request: int
    interval_ms: dict[str, int]


class InstrumentsResponse(BaseModel):
    items: list[InstrumentResponse]
    acquisition_limits: AcquisitionLimits


class StrategiesResponse(BaseModel):
    contract_version: Literal["STRATEGIES@2"] = "STRATEGIES@2"
    items: list[StrategyResponse]
    aliases: dict[str, str] = Field(default_factory=dict)
