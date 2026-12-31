"""The final four report strategies; explicit risk profiles keep old versions intact."""

from decimal import Decimal as D
from typing import Annotated, Literal
from dataclasses import replace

from pydantic import Field, model_validator

from candlelab.domain.numbers import DECIMAL_PATTERN, INDICATOR_CONTEXT, decimal_input, wire
from decimal import localcontext
from candlelab.domain.indicators.extended import PositiveDecimal
from candlelab.domain.report_strategies import (
    TradingParameters,
    ReportSpec,
    ReportStrategy,
    Feature,
    over,
    under,
)
from candlelab.domain.strategy_types import Window, StrategySpec

PROTECTED_IDS = {"TV_BAR_UP_DOWN@1", "TV_GREEDY@1", "TV_TECHNICAL_RATINGS@1"}
RISK_ENGINE_VERSION = "CANDLELAB_ENGINE@4"
RISK_EXECUTION_POLICY = "REPORT_MARKET_RISK@1"
SignedDecimal = Annotated[str, Field(pattern=DECIMAL_PATTERN, max_length=40)]


class CostParameters(TradingParameters):
    slippage_bps: PositiveDecimal = Field(
        default="5",
        title="Slippage adverso (bps)",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "1000"},
    )
    min_notional: PositiveDecimal = Field(
        default="5",
        title="Nocional mínimo de compra",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "1000000000000"},
    )
    end_policy: Literal["keep_open", "liquidate"] = Field(
        default="keep_open",
        title="Posição no fim da amostra",
        json_schema_extra={
            "x-enum-labels": {
                "keep_open": "Manter posição",
                "liquidate": "Liquidar no fechamento final",
            }
        },
    )

    @model_validator(mode="after")
    def costs(self):
        if not 0 <= D(self.slippage_bps) <= 1000 or not 0 <= D(self.min_notional) <= D("1e12"):
            raise ValueError("Exija 0 <= slippage_bps <= 1000 e 0 <= nocional <= 10^12.")
        for key in ("slippage_bps", "min_notional"):
            setattr(self, key, wire(decimal_input(getattr(self, key), key)))
        return self


class MarketRiskParameters(CostParameters):
    allocation_pct: PositiveDecimal = Field(
        default="95",
        title="Caixa disponível por entrada (%)",
        json_schema_extra={"x-decimal-exclusiveMinimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def allocation(self):
        if not 0 < D(self.allocation_pct) <= 100:
            raise ValueError("Exija 0 < allocation_pct <= 100.")
        self.allocation_pct = wire(decimal_input(self.allocation_pct, "allocation_pct"))
        return self


class DailyLossParameters(MarketRiskParameters):
    daily_loss_pct: PositiveDecimal = Field(
        default="1", title="Perda máxima do pico diário UTC (%)"
    )

    @model_validator(mode="after")
    def loss(self):
        if not 0 < D(self.daily_loss_pct) <= 100:
            raise ValueError("Exija 0 < daily_loss_pct <= 100.")
        self.daily_loss_pct = wire(decimal_input(self.daily_loss_pct, "daily_loss_pct"))
        return self


class GreedyParameters(CostParameters):
    entry_budget_pct: PositiveDecimal = Field(default="10", title="Caixa inicial por adição (%)")
    max_entries: int = Field(
        default=100, ge=1, le=10000, strict=True, title="Entradas máximas por posição"
    )
    max_daily_fills: int = Field(
        default=5,
        ge=1,
        le=10000,
        strict=True,
        title="Preenchimentos diários antes de bloquear compras",
    )
    tick: PositiveDecimal = Field(default="0.01", title="Tick de preço da proteção")
    stop_ticks: Window = Field(default=10, title="Distância do stop (ticks)")
    target_ticks: Window = Field(default=10, title="Distância do alvo (ticks)")

    @model_validator(mode="after")
    def budget_and_tick(self):
        if not 0 < D(self.entry_budget_pct) <= 100 or not 0 < D(self.tick) <= 1000000:
            raise ValueError("Exija orçamento em (0,100] e tick em (0,1000000].")
        self.entry_budget_pct = wire(decimal_input(self.entry_budget_pct, "entry_budget_pct"))
        self.tick = wire(decimal_input(self.tick, "tick"))
        return self


class RatingParameters(MarketRiskParameters):
    buy_threshold: SignedDecimal = Field(default="0.5", title="Rating mínimo para compra")
    sell_threshold: SignedDecimal = Field(default="-0.5", title="Rating máximo para saída")
    atr_period: Window = 14
    stop_atr: PositiveDecimal = Field(default="3", title="Stop inicial (ATR da entrada)")
    trail_activation_atr: PositiveDecimal = Field(
        default="5", title="Ativação do trailing (ATR da entrada)"
    )
    trail_distance_atr: PositiveDecimal = Field(
        default="2", title="Distância do trailing (ATR da entrada)"
    )

    @model_validator(mode="after")
    def thresholds(self):
        if not -1 <= D(self.sell_threshold) < D(self.buy_threshold) <= 1:
            raise ValueError("Exija -1 <= sell_threshold < buy_threshold <= 1.")
        if not all(
            0 < D(getattr(self, k)) <= 100
            for k in ("stop_atr", "trail_activation_atr", "trail_distance_atr")
        ):
            raise ValueError("Multiplicadores ATR devem estar em (0,100].")
        for key in (
            "buy_threshold",
            "sell_threshold",
            "stop_atr",
            "trail_activation_atr",
            "trail_distance_atr",
        ):
            setattr(self, key, wire(decimal_input(getattr(self, key), key)))
        return self


class FullRatingParameters(RatingParameters):
    group: Literal["all", "mas", "oscillators"] = Field(default="all", title="Grupo de Ratings")


class ADXBoxParameters(TradingParameters):
    period: Window = 14
    consolidation_bars: Window = 20
    lookback: Window = 20
    adx_limit: PositiveDecimal = "25"

    @model_validator(mode="after")
    def limit(self):
        if not 0 < D(self.adx_limit) <= 100:
            raise ValueError("Exija 0 < adx_limit <= 100.")
        return self


def bar_up_down(s, c, v, old):
    p = s.previous_candle
    return bool(p and c.close > c.open and c.open > p.close), bool(
        p and c.close < c.open and c.open < p.close
    )


def greedy(s, c, v, old):
    p = s.previous_candle
    sell = bool(p and c.open < p.low)
    buy = bool(p and c.open > p.high) or (s.in_position and c.close > c.open)
    return buy and not sell, sell


def ratings(s, c, v, old):
    current = v["rating"]
    return current is not None and current > D(
        s.p.buy_threshold
    ), current is not None and current < D(s.p.sell_threshold)


def adx_box(s, c, v, old):
    upper, lower = getattr(s, "box_upper", None), getattr(s, "box_lower", None)
    v.update(box_upper=upper, box_lower=lower)
    pc = s.previous_candle.close if s.previous_candle else None
    buy = over(c.close, upper, pc, old.get("box_upper"))
    sell = under(c.close, lower, pc, old.get("box_lower"))
    count = getattr(s, "consolidation_count", 0)
    count = count + 1 if v["adx"] is not None and v["adx"] < D(s.p.adx_limit) else 0
    s.consolidation_count = count
    if count >= s.p.consolidation_bars and v["range_upper"] is not None:
        s.box_upper, s.box_lower = v["range_upper"], v["range_lower"]
    return buy, sell


SPECS = {
    "TV_BAR_UP_DOWN@1": ReportSpec(
        1,
        "Bar up/down — limite diário UTC",
        DailyLossParameters,
        lambda p: (),
        bar_up_down,
        (),
        (),
        "Compra com C>O e O>C anterior; vende no caso simétrico. Ao perder o limite do pico patrimonial diário no fechamento, bloqueia compras e agenda saída na próxima abertura.",
        True,
    ),
    "TV_GREEDY@1": ReportSpec(
        6,
        "Greedy — adições e proteção em ticks",
        GreedyParameters,
        lambda p: (),
        greedy,
        (),
        (),
        "Gap acima da máxima anterior compra; gap abaixo da mínima anterior vende. Quando comprado, candle verde pode adicionar. Orçamento por adição, limite de entradas/preenchimentos e TP/SL em ticks.",
        True,
    ),
    "TV_ADX_BREAKOUT@1": ReportSpec(
        17,
        "ADX breakout — caixa de consolidação",
        ADXBoxParameters,
        lambda p: (
            Feature(
                "DMI@1",
                {"period": p.period},
                {"adx": "adx", "plus_di": "plus_di", "minus_di": "minus_di"},
            ),
            Feature(
                "DONCHIAN@3",
                {"period": p.lookback, "window": "including_current"},
                {"range_upper": "upper", "range_lower": "lower"},
            ),
        ),
        adx_box,
        ("adx", "plus_di", "minus_di", "range_upper", "range_lower", "box_upper", "box_lower"),
        ("box_upper", "box_lower"),
        "Após consolidação com ADX baixo, conserva caixa de máximas/mínimas. Cruza bordas no fechamento para mercado na abertura seguinte. Usa a caixa conhecida antes do candle, sem atualizar a borda retroativamente.",
        True,
    ),
}


_HISTORICAL_RATING = ReportSpec(
    21,
    "Technical Ratings — grupo MAs 15",
    RatingParameters,
    lambda p: (
        Feature("TECHNICAL_RATINGS_MA@1", {}, {"rating": "rating"}),
        Feature("ATR@2", {"period": p.atr_period}, {"atr": "value"}),
    ),
    ratings,
    ("rating", "atr"),
    ("rating", "atr"),
    "Média dos 15 votos de médias da edição local. Compra acima do limite positivo e vende abaixo do negativo, com stop e trailing baseados no ATR congelado na entrada. Não é o grupo completo de osciladores do TradingView.",
    True,
)


SPECS["TV_TECHNICAL_RATINGS@2"] = replace(
    _HISTORICAL_RATING,
    name="Technical Ratings — grupo completo de 26 componentes",
    parameters=FullRatingParameters,
    features=lambda p: (
        Feature(
            "TECHNICAL_RATINGS@3",
            {"group": p.group, "ma_rules": "confirmed_cloud"},
            {"rating": "rating"},
        ),
        Feature("ATR@2", {"period": p.atr_period}, {"atr": "value"}),
    ),
    rules="Rating de 15 médias e 11 osciladores, com seleção de grupo; mantém custos e proteções explícitas. Versão histórica @1 preservada.",
)
PROTECTED_IDS.add("TV_TECHNICAL_RATINGS@2")


def is_final_strategy(identifier):
    from candlelab.domain.strategy_aliases import canonical_strategy_id

    return canonical_strategy_id(identifier) in SPECS


def final_spec(identifier):
    if identifier == "TV_TECHNICAL_RATINGS@1":
        return _HISTORICAL_RATING
    return SPECS[identifier]


def register_final_strategies(registry):
    for key, spec in SPECS.items():
        risk = key in PROTECTED_IDS
        registry[key] = StrategySpec(
            name=spec.name,
            parameters=spec.parameters,
            factory=lambda p, s=spec: ReportStrategy(p, s),
            category="individual",
            allows_position_additions=key == "TV_GREEDY@1",
            rules=spec.rules,
            limitations=(
                "Política de risco versionada: slippage, orçamento e nocional são explícitos. Proteções podem vender na barra de entrada; alvo favorável novo só vale na próxima. Stop tem prioridade sobre alvo em ambiguidade; não recompra após saída na mesma barra. Não disponível em grupos por votos."
                if risk
                else "Adaptação da caixa do relatório local; não é réplica nativa Rob Booker. Usa a política de mercado da aplicação, sem slippage. Pode ser combinada por votos."
            )
            + " Não certifica igualdade com TradingView ou rentabilidade.",
        )


def final_series(key):
    from candlelab.domain.series import SeriesDescriptor, descriptor

    fields = list(final_spec(key).outputs)
    extra = {
        "TV_BAR_UP_DOWN@1": ("daily_peak", "daily_blocked"),
        "TV_GREEDY@1": (
            "entry_count",
            "average_entry",
            "protective_stop",
            "take_profit",
            "daily_fills",
        ),
        "TV_TECHNICAL_RATINGS@1": ("entry_atr", "protective_stop", "trailing_stop"),
        "TV_TECHNICAL_RATINGS@2": ("entry_atr", "protective_stop", "trailing_stop"),
    }
    fields.extend(extra.get(key, ()))
    result = {}
    for name in fields:
        if name == "rating":
            item = SeriesDescriptor(
                label=name,
                unit="rating",
                pane="rating",
                bounds=(-1, 1),
                threshold_parameters=("buy_threshold", "sell_threshold"),
            )
        elif name in ("daily_peak",):
            item = SeriesDescriptor(label=name, unit="quote_currency", pane="daily_equity")
        elif name == "daily_blocked":
            item = SeriesDescriptor(label=name, unit="state", pane="daily_blocked", bounds=(0, 1))
        elif name in ("entry_count", "daily_fills"):
            item = SeriesDescriptor(label=name, unit="count", pane=name)
        elif name in ("plus_di", "minus_di"):
            item = SeriesDescriptor(label=name, unit="index", pane="dmi", bounds=(0, 100))
        elif name == "entry_atr":
            item = SeriesDescriptor(label=name, unit="price", pane="atr")
        else:
            item = descriptor(name)
        labels = {
            "rating": "Rating de médias",
            "daily_peak": "Pico diário",
            "daily_blocked": "Bloqueio diário",
            "entry_count": "Entradas na posição",
            "daily_fills": "Execuções no dia",
            "plus_di": "+DI",
            "minus_di": "−DI",
            "entry_atr": "ATR da entrada",
            "average_entry": "Preço médio",
            "protective_stop": "Stop de proteção",
            "take_profit": "Alvo",
            "trailing_stop": "Stop móvel",
            "box_upper": "Caixa superior",
            "box_lower": "Caixa inferior",
            "range_upper": "Máxima da janela",
            "range_lower": "Mínima da janela",
            "adx": "ADX",
            "atr": "ATR",
        }
        item = item.model_copy(update={"label": labels.get(name, item.label)})
        result[name] = item.model_dump(mode="json")
    return result


def slippage_rate(parameters):
    with localcontext(INDICATOR_CONTEXT):
        return D(parameters.slippage_bps) / 10000
