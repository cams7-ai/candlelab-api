"""Additional causal momentum, rank and adaptive price components."""

from .kernels import candle_source

from collections import deque
from decimal import Decimal as D
from pydantic import Field, model_validator
from candlelab.domain.strategy_types import Parameters, Window
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import decimal_input, wire
from .extended import Period, FirstEMA, Rolling, Channel, TrueRange, PositiveDecimal
from .market_components import OscillatorParameters
from .oscillator_components import AtLeastTwo, SeriesRSI, TrueStrength, StrengthParameters
from .report_components import ContiguousWilder
from .statistics import PopulationDeviation
from .kernels import (
    MACDKernel,
    center_values,
    sum_squares,
    sum_products,
    correlation_denominator,
    bounded_correlation,
    stochastic_percentage,
)


class StochRSIParameters(Parameters):
    rsi_period: Window = Field(default=14, title="Período do RSI")
    stoch_period: Window = Field(default=14, title="Faixa estocástica do RSI")
    k_period: Window = Field(default=3, title="Suavização K (SMA)")
    d_period: Window = Field(default=3, title="Suavização D (SMA)")


class RCIParameters(Parameters):
    period: AtLeastTwo = 14


class RibbonParameters(Parameters):
    short: AtLeastTwo = Field(default=9, title="Janela curta")
    medium: AtLeastTwo = Field(default=26, title="Janela intermediária")
    long: AtLeastTwo = Field(default=52, title="Janela longa")

    @model_validator(mode="after")
    def ordered(self):
        if not self.short < self.medium < self.long:
            raise ValueError("Exija short < medium < long.")
        return self


class KlingerParameters(OscillatorParameters):
    fast: Window = Field(default=34, title="EMA rápida")
    slow: Window = Field(default=55, title="EMA lenta")
    signal: Window = Field(default=13, title="EMA do sinal")


class SMIParameters(Parameters):
    period: Window = Field(default=10, title="Amplitude (candles)")
    smooth: Window = Field(default=3, title="Dupla suavização EMA")
    signal: Window = Field(default=3, title="Período do sinal (EMA)")


class ErgodicParameters(Parameters):
    first_period: Window = Field(default=5, title="Primeira suavização EMA")
    second_period: Window = Field(default=20, title="Segunda suavização EMA")
    signal: Window = Field(default=5, title="EMA do sinal")


class VigorParameters(Period):
    period: Window = 10


class RelativeVolatilityParameters(Parameters):
    std_period: Window = Field(default=10, title="Janela do desvio populacional")
    smooth: Window = Field(default=14, title="Suavização Wilder")


class MedianParameters(Period):
    ema_period: Window = Field(default=20, title="EMA da mediana")
    atr_period: Window = Field(default=14, title="Período do ATR")
    multiplier: PositiveDecimal = Field(
        default="2",
        title="Multiplicador do ATR",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.multiplier = wire(decimal_input(self.multiplier, "multiplier"))
        if not 0 <= D(self.multiplier) <= 100:
            raise ValueError("Exija multiplier em [0,100].")
        return self


def scalar(number):
    return {"value": number}


class StochRSI:
    def __init__(self, p):
        self.rsi, self.high, self.low = (
            SeriesRSI(p.rsi_period),
            Rolling(p.stoch_period, "max"),
            Rolling(p.stoch_period, "min"),
        )
        self.k, self.d = Rolling(p.k_period), Rolling(p.d_period)

    def update(self, c):
        rsi = self.rsi.update(c.close)
        high, low = self.high.update(rsi), self.low.update(rsi)
        raw = (
            stochastic_percentage(rsi, low, high - low)
            if high is not None and high != low
            else None
        )
        k = self.k.update(raw)
        return dict(k=k, d=self.d.update(k))


class McGinley:
    def __init__(self, period):
        self.period, self.value = period, None

    def update(self, c):
        self.value = (
            c.close
            if self.value is None
            else self.value + (c.close - self.value) / (self.period * (c.close / self.value) ** 4)
        )
        if not D("1e-100") <= abs(self.value) <= D("1e100"):
            raise invalid(
                "indicator",
                "McGinley atingiu zero ou excedeu a magnitude admitida: módulo entre 10^-100 e 10^100.",
            )
        return scalar(self.value)


class RankCorrelation:
    def __init__(self, period):
        self.period, self.rows = period, deque(maxlen=period)
        self.time = [D(i) - D(period - 1) / 2 for i in range(period)]
        self.time_variance = sum_squares(self.time)

    def update(self, c):
        self.rows.append(c.close)
        if len(self.rows) < self.period:
            return None
        ordered = sorted(enumerate(self.rows), key=lambda item: item[1])
        ranks = [D(0)] * self.period
        start = 0
        while start < self.period:
            end = start + 1
            while end < self.period and ordered[end][1] == ordered[start][1]:
                end += 1
            rank = D(start + 1 + end) / 2
            for j in range(start, end):
                ranks[ordered[j][0]] = rank
            start = end
        centered = center_values(ranks, D(self.period + 1) / 2)
        denominator = correlation_denominator(sum_squares(centered), self.time_variance)
        if not denominator:
            return None
        return bounded_correlation(
            sum_products(centered, self.time), denominator, scale=100, limit=100
        )


class RCI:
    def __init__(self, period):
        self.rank = RankCorrelation(period)

    def update(self, c):
        return scalar(self.rank.update(c))


class RCIRibbon:
    def __init__(self, p):
        self.nodes = [RankCorrelation(v) for v in (p.short, p.medium, p.long)]

    def update(self, c):
        return dict(zip(("short", "medium", "long"), (node.update(c) for node in self.nodes)))


class Klinger:
    def __init__(self, p):
        self.oscillator = MACDKernel(p.fast, p.slow, p.signal, first_close=True)
        self.previous_sum, self.previous_range, self.trend, self.cumulative = None, None, -1, D(0)

    def update(self, c):
        total = c.high + c.low + c.close
        dm = c.high - c.low
        if self.previous_sum is None:
            self.cumulative = dm
            trend = -1
        else:
            trend = 1 if total > self.previous_sum else -1
            self.cumulative = (
                self.cumulative + dm if trend == self.trend else self.previous_range + dm
            )
        force = (
            c.base_volume
            * 2
            * ((dm / self.cumulative if self.cumulative else D(1)) - 1)
            * trend
            * 100
        )
        self.previous_sum, self.previous_range, self.trend = total, dm, trend
        value, signal = self.oscillator.update_pair(force)
        return dict(value=value, signal=signal)


class StochasticMomentum:
    def __init__(self, p):
        self.channel = Channel(p.period)
        self.distance = [FirstEMA(p.smooth), FirstEMA(p.smooth)]
        self.range = [FirstEMA(p.smooth), FirstEMA(p.smooth)]
        self.signal = FirstEMA(p.signal)

    def update(self, c):
        channel = self.channel.update(c)
        high, low = channel["upper"], channel["lower"]
        distance = c.close - (high + low) / 2 if high is not None else None
        span = high - low if high is not None else None
        for numerator, denominator in zip(self.distance, self.range):
            distance, span = numerator.update(distance), denominator.update(span)
        smi = 200 * distance / span if span else None
        return dict(value=smi, signal=self.signal.update(smi))


class Ergodic:
    def __init__(self, p):
        self.strength = TrueStrength(
            StrengthParameters(
                long_period=p.first_period, short_period=p.second_period, signal=p.signal
            ),
            scale=D(1),
        )

    def update(self, c):
        values = self.strength.update(c)
        return {
            **values,
            "histogram": values["value"] - values["signal"]
            if values["value"] is not None and values["signal"] is not None
            else None,
        }


class Symmetric4:
    def __init__(self):
        self.rows = deque(maxlen=4)

    def update(self, value):
        self.rows.append(value)
        return (
            sum_products(self.rows, (1, 2, 2, 1)) / 6
            if len(self.rows) == 4 and all(v is not None for v in self.rows)
            else None
        )


class RelativeVigor:
    def __init__(self, period):
        self.body, self.range = Symmetric4(), Symmetric4()
        self.numerator, self.denominator, self.signal = (
            Rolling(period),
            Rolling(period),
            Symmetric4(),
        )

    def update(self, c):
        numerator = self.numerator.update(self.body.update(c.close - c.open))
        denominator = self.denominator.update(self.range.update(c.high - c.low))
        vigor = numerator / denominator if numerator is not None and denominator else None
        return dict(value=vigor, signal=self.signal.update(vigor))


class RelativeVolatility:
    def __init__(self, p):
        self.std, self.up, self.down, self.previous = (
            PopulationDeviation(p.std_period),
            ContiguousWilder(p.smooth),
            ContiguousWilder(p.smooth),
            None,
        )

    def update(self, c):
        deviation = self.std.update(c.close)
        change = c.close - self.previous if self.previous is not None else D(0)
        self.previous = c.close
        up = self.up.update(deviation if change >= 0 else D(0))
        down = self.down.update(deviation if change < 0 else D(0))
        return scalar(
            100 * up / (up + down) if up is not None and down is not None and up + down else None
        )


class MedianBands:
    def __init__(self, p):
        self.rows = deque(maxlen=p.period)
        self.ema, self.atr, self.multiplier = (
            FirstEMA(p.ema_period),
            TrueRange(p.atr_period),
            D(p.multiplier),
        )

    def update(self, c):
        self.rows.append(candle_source(c, "hl2"))
        atr = self.atr.update(c)["value"]
        median = None
        if len(self.rows) == self.rows.maxlen:
            ordered = sorted(self.rows)
            n = len(ordered)
            median = ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2
        return dict(
            median=median,
            ema=self.ema.update(median),
            upper=median + self.multiplier * atr
            if median is not None and atr is not None
            else None,
            lower=median - self.multiplier * atr
            if median is not None and atr is not None
            else None,
        )
