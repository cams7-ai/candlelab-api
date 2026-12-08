"""Independent, versioned indicator jobs: no portfolio, signals or trading rules."""

import json
from typing import Any
from pydantic import Field, model_validator
from candlelab.domain.strategy_types import Parameters
from candlelab.domain.observation import observe_candle
from candlelab.domain.indicators.intrabar_sources import MINUTE_SOURCE_IDS, INTRABAR_IDS
from candlelab.domain.errors import invalid
from candlelab.domain.indicators.runtime import IndicatorGraph, resolve_indicator
from candlelab.domain.numbers import NUMERIC_POLICY, wire
from candlelab.domain.series import SeriesDescriptor
from candlelab.domain.indicators.market_registry import market_presentation
from candlelab.domain.indicators.oscillator_registry import oscillator_presentation
from candlelab.domain.indicators.advanced_registry import advanced_presentation
from candlelab.domain.indicators.trend_registry import trend_presentation
from candlelab.domain.indicators.context_registry import context_presentation
from candlelab.domain.indicators.confirmation_registry import confirmation_presentation
from candlelab.domain.indicators.intrabar_registry import intrabar_presentation
from candlelab.domain.indicators.geometry_registry import geometry_presentation
from candlelab.domain.indicators.calendar_registry import calendar_presentation
from candlelab.domain.indicators.profile_registry import profile_presentation
from candlelab.domain.indicators.comparison_registry import comparison_presentation
from candlelab.domain.indicators.external_registry import external_presentation
from candlelab.domain.indicators.lunar import lunar_presentation
from candlelab.domain.indicators.full_ratings import full_ratings_presentation
from candlelab.domain.indicators.calendar_variants import calendar_variants_presentation

from candlelab.domain.indicators.ratings_timeframes import timeframe_ratings_presentation

ANALYSIS_ID = "INDICATOR_ANALYSIS@1"


class IndicatorSelection(Parameters):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    indicator_id: str = Field(min_length=1, max_length=100)
    parameters: dict[str, Any] = Field(default_factory=dict)
    outputs: list[str] | None = Field(
        default=None, min_length=1, max_length=36, exclude_if=lambda v: v is None
    )

    @model_validator(mode="after")
    def calculation(self):
        spec, parameters = resolve_indicator(self.indicator_id, self.parameters)
        if self.outputs is not None:
            if len(set(self.outputs)) != len(self.outputs) or not set(self.outputs) <= set(
                spec.outputs
            ):
                raise ValueError("Selecione saídas distintas publicadas pelo indicador.")
            # Canonical registry order; selecting every output preserves old snapshots.
            outputs = [key for key in spec.outputs if key in self.outputs]
            self.outputs = None if outputs == list(spec.outputs) else outputs
        self.parameters = parameters.model_dump()
        return self


class AnalysisRequest(Parameters):
    time_window_id: str | None = Field(
        default=None, min_length=1, max_length=128, exclude_if=lambda value: value is None
    )
    dataset_sources: dict[str, dict[str, str]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    indicators: list[IndicatorSelection] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def unique_keys(self):
        if self.time_window_id and not any(
            s.indicator_id == "PRIOR_DAY_VOLUME_PROFILE@1" for s in self.indicators
        ):
            raise ValueError(
                "A janela de processamento requer PRIOR_DAY_VOLUME_PROFILE@1 nesta análise."
            )
        for key, sources in self.dataset_sources.items():
            selected = next((s for s in self.indicators if s.key == key), None)
            if (
                selected is None
                or not (
                    selected.indicator_id in {"RETURN_CORRELATION@1", "CORRELATION@2"}
                    or selected.indicator_id.startswith("BREADTH_")
                    or selected.indicator_id in MINUTE_SOURCE_IDS
                )
                or not 1 <= len(sources) <= 100
                or any(
                    not isinstance(k, str) or len(k) > 30 or not v or len(v) > 100
                    for k, v in sources.items()
                )
            ):
                raise ValueError("Vínculo de datasets inválido ou indicador incompatível.")
        if len({s.key for s in self.indicators}) != len(self.indicators):
            raise ValueError("Use identificadores únicos para os indicadores selecionados.")
        if (
            any(
                "comparison_json" in s.parameters or "snapshot_json" in s.parameters
                for s in self.indicators
            )
            and len(self.model_dump_json().encode()) > 8 * 1024 * 1024
        ):
            raise ValueError(
                "Os snapshots de comparação combinados excedem o limite de 8 MiB da análise."
            )
        return self


def analysis_metadata(request):
    result = {}
    overlays = {
        "SMA",
        "EMA",
        "BOLLINGER",
        "DONCHIAN",
        "VWAP",
        "WMA",
        "HMA",
        "VWMA",
        "KELTNER",
        "SUPERTREND",
        "PARABOLIC_SAR",
        "PIVOTS",
        "ICHIMOKU",
    }
    labels = {
        "value": "Valor",
        "mean": "Média",
        "upper": "Superior",
        "lower": "Inferior",
        "signal": "Sinal",
        "histogram": "Histograma",
        "state": "Estado",
        "raw": "K bruto",
        "k": "K",
        "d": "D",
        "plus_di": "+DI",
        "minus_di": "−DI",
        "adx": "ADX",
        "atr": "ATR",
        "pivot_time_ms": "Origem do pivô (UTC ms)",
        "acceleration": "Aceleração",
        "conversion": "Conversão",
        "base": "Base",
        "span_a": "Span A causal",
        "span_b": "Span B causal",
        "rating": "Rating de médias",
    }
    for selected in request.indicators:
        spec, _ = resolve_indicator(selected.indicator_id, selected.parameters)
        kind = selected.indicator_id.split("@")[0]
        for output in selected.outputs or spec.outputs:
            presentation = None
            for presenter in (
                calendar_variants_presentation,
                market_presentation,
                oscillator_presentation,
                advanced_presentation,
                trend_presentation,
                context_presentation,
                confirmation_presentation,
                intrabar_presentation,
                geometry_presentation,
                calendar_presentation,
                profile_presentation,
                comparison_presentation,
                external_presentation,
                lunar_presentation,
                full_ratings_presentation,
                timeframe_ratings_presentation,
            ):
                presentation = presenter(selected.indicator_id, output, selected.key)
                if presentation is not None:
                    break
            if (
                selected.indicator_id == "ANALYST_PRICE_TARGET@1"
                and output in {"low", "mean", "high"}
                and selected.parameters.get("quote_currency") == "USD"
            ):
                presentation = SeriesDescriptor(
                    label=f"{selected.key} · {output} (USD)", unit="USD", pane=selected.key + "_usd"
                ).model_dump(mode="json")
            if presentation is not None:
                result[f"{selected.key}__{output}"] = presentation
                continue
            unit, bounds, style = "price", None, "line"
            pane = "price" if kind in overlays else selected.key
            if output == "pivot_time_ms":
                unit, pane = "timestamp_ms", selected.key + "_time"
            elif output == "state":
                unit, bounds, pane = "state", (-1, 1), selected.key + "_state"
            elif output == "atr":
                pane = selected.key + "_atr"
            elif kind in ("RSI", "STOCHASTIC") or output in ("plus_di", "minus_di", "adx"):
                unit, bounds = "index", (0, 100)
            elif kind == "TECHNICAL_RATINGS_MA":
                unit, bounds = "rating", (-1, 1)
                pane = selected.key if output == "rating" else selected.key + "_votes"
            elif kind == "CCI":
                unit = "index"
            elif kind == "ROC":
                unit = "percent"
            elif kind == "VOLUME_MEAN":
                unit, style = "volume", "histogram"
            if output == "histogram":
                style = "histogram"
            result[f"{selected.key}__{output}"] = SeriesDescriptor(
                label=f"{selected.key} · {labels.get(output, output)}",
                unit=unit,
                pane=pane,
                style=style,
                bounds=bounds,
            ).model_dump(mode="json")
    return result


def simulate_analysis(candles, parameters, heartbeat=None, analysis_sources=None):
    request = (
        AnalysisRequest.model_validate_json(parameters["indicators_json"])
        if set(parameters) == {"indicators_json"}
        else AnalysisRequest.model_validate(parameters)
    )
    graph, points, available = IndicatorGraph(), [], set()
    readers = []
    for selected in request.indicators:
        if selected.indicator_id in MINUTE_SOURCE_IDS and request.dataset_sources.get(selected.key):
            from candlelab.domain.indicators.profile_sources import profile_source_reader

            if not analysis_sources or selected.key not in analysis_sources:
                raise invalid("dataset_sources", "Fonte auxiliar de 1m não carregada.")
            if selected.indicator_id in INTRABAR_IDS:
                from candlelab.domain.indicators.intrabar_sources import intrabar_source_reader

                read = intrabar_source_reader(
                    analysis_sources[selected.key],
                    selected.indicator_id,
                    selected.parameters,
                    heartbeat,
                )
            else:
                read = profile_source_reader(
                    analysis_sources[selected.key], selected.parameters, heartbeat
                )
        else:
            read = graph.prepare(selected.indicator_id, selected.parameters)
        readers.append((selected, read))
    for count, candle in enumerate(candles, 1):
        if heartbeat and count % 100 == 0:
            heartbeat()
        values = {}
        for selected, read in readers:
            calculated = read(candle)
            calculated = {
                key: value
                for key, value in calculated.items()
                if selected.outputs is None or key in selected.outputs
            }
            if any(value is not None for value in calculated.values()):
                available.add(selected.key)
            values.update(
                {f"{selected.key}__{key}": wire(value) for key, value in calculated.items()}
            )
        points.append(dict(open_time_ms=candle.open_time_ms, values=values))
        observe_candle(count, candle)
    if not points:
        raise invalid("dataset", "Dataset vazio.")
    return dict(
        summary=None,
        indicators=points,
        events=[],
        equity=[],
        ledger=[],
        evaluations=[],
        diagnostics=[
            f"NO_VALID_VALUES:{s.key}" for s in request.indicators if s.key not in available
        ]
        + [
            f"MOCK_PRICE_TARGET:{s.key}"
            for s in request.indicators
            if s.indicator_id == "ANALYST_PRICE_TARGET@1"
            and (
                str(s.parameters.get("source", "")).startswith("MOCK")
                or any(
                    str(row.get("provider", "")).startswith("MOCK")
                    for row in json.loads(s.parameters["snapshot_json"])
                )
            )
        ]
        + [
            f"MOCK_OPEN_INTEREST:{s.key}"
            for s in request.indicators
            if s.indicator_id == "OPEN_INTEREST@1"
            and str(s.parameters.get("source", "")).startswith("MOCK_OPEN_INTEREST@1")
        ],
        numeric_policy=NUMERIC_POLICY,
    )
