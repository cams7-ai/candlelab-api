"""Per-execution, causal indicator graph shared by compatible strategy consumers.

A node is identified by a versioned ID and validated parameters. Identical requests
in one graph update once per candle. No state is shared between runs or datasets.
"""

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Literal, Protocol

from pydantic import Field, ValidationError

from candlelab.domain.observation import observe
from candlelab.domain.candles import Candle
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import INDICATOR_CONTEXT
from candlelab.domain.strategy_types import Parameters, Window
from . import Bands, MACD, MovingAverage, RSI, Volatility


class WindowParameters(Parameters):
    period: Window = 20


class RSIParameters(Parameters):
    period: Window = 14


class BandParameters(WindowParameters):
    deviations: str = Field(default="2", pattern=r"^[0-9]+(?:\.[0-9]+)?$", max_length=40)

    def model_post_init(self, context):
        if not Decimal("0.1") <= Decimal(self.deviations) <= 10:
            raise ValueError("Exija 0.1 <= deviations <= 10.")
        self.deviations = str(Decimal(self.deviations).normalize())


class ROCParameters(Parameters):
    period: Window = 5


class VWAPParameters(Parameters):
    anchor: Literal["utc_day"] = "utc_day"


class ScalarNode:
    def __init__(self, calculator):
        self.calculator = calculator

    def update(self, candle):
        return {"value": self.calculator.update(candle.close)}


class TupleNode:
    def __init__(self, calculator, keys, candle_input=False):
        self.calculator, self.keys, self.candle_input = calculator, keys, candle_input

    def update(self, candle):
        source = candle if self.candle_input else candle.close
        return dict(zip(self.keys, self.calculator.update(source)))


class PriorWindow:
    def __init__(self, period, operation):
        self.period, self.operation = period, operation
        self.history = deque(maxlen=period)

    def update(self, candle):
        result = {"value": None}
        if self.operation == "channel":
            result = {"lower": None, "upper": None}
        if len(self.history) == self.period:
            if self.operation == "roc":
                result = {"value": (candle.close / self.history[0].close - 1) * 100}
            elif self.operation == "volume":
                result = {"value": sum(c.base_volume for c in self.history) / self.period}
            else:
                result = {
                    "lower": min(c.low for c in self.history),
                    "upper": max(c.high for c in self.history),
                }
        self.history.append(candle)
        return result


class DailyVWAP:
    def __init__(self):
        self.day = None
        self.total = self.volume = Decimal(0)

    def update(self, candle):
        day = candle.open_time_ms // 86400000
        if day != self.day:
            self.day, self.total, self.volume = day, Decimal(0), Decimal(0)
        self.total += (candle.high + candle.low + candle.close) / 3 * candle.base_volume
        self.volume += candle.base_volume
        return {"value": self.total / self.volume if self.volume else None}


class IndicatorNode(Protocol):
    def update(self, candle: Candle) -> dict[str, Decimal | None]: ...


@dataclass(frozen=True)
class IndicatorSpec:
    name: str
    parameters: type[Parameters]
    factory: Callable[[Parameters], IndicatorNode]
    outputs: tuple[str, ...]
    source: str
    initialization: str
    required_interval: str | None = None


# These versions deliberately retain 0.3 numerical semantics, including seeds.
REGISTRY = {
    "SMA@1": IndicatorSpec(
        "Média simples",
        WindowParameters,
        lambda p: ScalarNode(MovingAverage(p.period)),
        ("value",),
        "close",
        "SMA_WINDOW",
    ),
    "EMA@1": IndicatorSpec(
        "Média exponencial",
        WindowParameters,
        lambda p: ScalarNode(MovingAverage(p.period, True)),
        ("value",),
        "close",
        "SMA_SEEDED_EMA",
    ),
    "RSI@1": IndicatorSpec(
        "RSI Wilder",
        RSIParameters,
        lambda p: ScalarNode(RSI(p.period)),
        ("value",),
        "close",
        "WILDER_GAIN_LOSS_SMA_SEED",
    ),
    "BOLLINGER@1": IndicatorSpec(
        "Bandas de Bollinger",
        BandParameters,
        lambda p: TupleNode(Bands(p.period, p.deviations), ("mean", "lower", "upper")),
        ("mean", "lower", "upper"),
        "close",
        "POPULATION_VARIANCE",
    ),
    "VOLATILITY@1": IndicatorSpec(
        "ATR e ADX Wilder",
        RSIParameters,
        lambda p: TupleNode(Volatility(p.period), ("atr", "adx"), True),
        ("atr", "adx"),
        "ohlc",
        "SKIP_FIRST_TR_DM_WILDER",
    ),
    "MACD@1": IndicatorSpec(
        "MACD 12/26/9",
        Parameters,
        lambda p: TupleNode(MACD(), ("macd", "signal")),
        ("macd", "signal"),
        "close",
        "SMA_SEEDED_EMAS",
    ),
    "ROC@1": IndicatorSpec(
        "Retorno percentual",
        ROCParameters,
        lambda p: PriorWindow(p.period, "roc"),
        ("value",),
        "close",
        "PRIOR_CLOSE_WINDOW",
    ),
    "DONCHIAN@1": IndicatorSpec(
        "Canal de extremos anteriores",
        WindowParameters,
        lambda p: PriorWindow(p.period, "channel"),
        ("lower", "upper"),
        "high_low",
        "EXCLUDE_CURRENT_CANDLE",
    ),
    "VOLUME_MEAN@1": IndicatorSpec(
        "Média de volume anterior",
        WindowParameters,
        lambda p: PriorWindow(p.period, "volume"),
        ("value",),
        "base_volume",
        "EXCLUDE_CURRENT_CANDLE",
    ),
    "VWAP@1": IndicatorSpec(
        "VWAP diário UTC",
        VWAPParameters,
        lambda p: DailyVWAP(),
        ("value",),
        "hlc3_base_volume",
        "RESET_UTC_DAY",
    ),
}


def resolve_indicator(indicator_id, parameters=None):
    spec = REGISTRY.get(indicator_id)
    if spec is None:
        raise invalid("indicator_id", "Indicador/versão desconhecido.")
    try:
        return spec, spec.parameters.model_validate({} if parameters is None else parameters)
    except (ValidationError, ValueError) as exc:
        raise invalid("parameters", str(exc)) from None


def indicator_catalog():
    return [
        dict(
            id=key,
            name=spec.name,
            parameters_schema=spec.parameters.model_json_schema(),
            defaults=spec.parameters().model_dump(),
            outputs=list(spec.outputs),
            source=spec.source,
            initialization=spec.initialization,
            **({"required_interval": spec.required_interval} if spec.required_interval else {}),
        )
        for key, spec in REGISTRY.items()
    ]


class IndicatorGraph:
    def __init__(self):
        self.nodes = {}
        self.last_time = None
        self.candle = None
        self.cache = {}
        self.update_count = 0

    def _check_candle(self, candle):
        if self.last_time is not None and candle.open_time_ms < self.last_time:
            raise invalid("candle", "Indicadores exigem ordem temporal crescente.")
        if candle.open_time_ms == self.last_time and candle != self.candle:
            raise invalid("candle", "Candle conflitante no mesmo instante da execução.")

    def prepare(self, indicator_id, parameters):
        """Resolve once; large immutable snapshots are not reparsed per candle."""
        spec, parsed = resolve_indicator(indicator_id, parameters)
        key = (indicator_id, parsed.model_dump_json())

        def read(candle):
            self._check_candle(candle)
            return self._read_resolved(spec, parsed, key, candle)

        return read

    def read(self, indicator_id, parameters, candle):
        self._check_candle(candle)
        return self.prepare(indicator_id, parameters)(candle)

    def _read_resolved(self, spec, parsed, key, candle):
        # Reject malformed requests and late dependencies before changing the
        # graph's clock or discarding a valid candle's cached results.
        if key not in self.nodes and self.update_count and candle.open_time_ms != self.started_at:
            raise invalid("indicator", "Dependências devem iniciar no primeiro candle.")
        if candle.open_time_ms != self.last_time:
            self.last_time, self.candle, self.cache = candle.open_time_ms, candle, {}
        if key not in self.cache:
            if key not in self.nodes:
                self.nodes[key] = spec.factory(parsed)
                observe(
                    "indicator",
                    indicator_id=key[0],
                    parameters=parsed,
                    open_time_ms=candle.open_time_ms,
                )
            with localcontext(INDICATOR_CONTEXT):
                self.cache[key] = self.nodes[key].update(candle)
            if not self.update_count:
                self.started_at = candle.open_time_ms
            self.update_count += 1
        return dict(self.cache[key])


def bind_indicators(strategy, graph=None):
    """Bind a single graph before evaluating any member of a composition."""
    graph = graph if graph is not None else IndicatorGraph()
    if hasattr(strategy, "indicator_graph"):
        strategy.indicator_graph = graph
    for member in getattr(strategy, "strategies", ()):
        bind_indicators(member, graph)
    return graph


from .extended import register_extended  # noqa: E402

register_extended(REGISTRY, IndicatorSpec)


from .report_components import register_report_components  # noqa: E402

register_report_components(REGISTRY, IndicatorSpec)


from .market_registry import register_market_components  # noqa: E402

register_market_components(REGISTRY, IndicatorSpec)


from .oscillator_registry import register_oscillators  # noqa: E402

register_oscillators(REGISTRY, IndicatorSpec)


from .advanced_registry import register_advanced  # noqa: E402

register_advanced(REGISTRY, IndicatorSpec)


from .trend_registry import register_trends  # noqa: E402

register_trends(REGISTRY, IndicatorSpec)


from .context_registry import register_context  # noqa: E402

register_context(REGISTRY, IndicatorSpec)


from .confirmation_registry import register_confirmations  # noqa: E402

register_confirmations(REGISTRY, IndicatorSpec)


from .intrabar_registry import register_intrabar  # noqa: E402

register_intrabar(REGISTRY, IndicatorSpec)


from .geometry_registry import register_geometry  # noqa: E402

register_geometry(REGISTRY, IndicatorSpec)


from .calendar_registry import register_calendar  # noqa: E402

register_calendar(REGISTRY, IndicatorSpec)


from .profile_registry import register_profiles  # noqa: E402

register_profiles(REGISTRY, IndicatorSpec)


from .comparison_registry import register_comparisons  # noqa: E402

register_comparisons(REGISTRY, IndicatorSpec)


from .external_registry import register_external  # noqa: E402
from .lunar import register_lunar  # noqa: E402

register_external(REGISTRY, IndicatorSpec)
register_lunar(REGISTRY, IndicatorSpec)


from .full_ratings import register_full_ratings  # noqa: E402

register_full_ratings(REGISTRY, IndicatorSpec)


from .calendar_variants import register_calendar_variants  # noqa: E402

register_calendar_variants(REGISTRY, IndicatorSpec)

from .ratings_timeframes import register_timeframe_ratings  # noqa: E402

register_timeframe_ratings(REGISTRY, IndicatorSpec)
