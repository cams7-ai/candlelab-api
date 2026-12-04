"""Causal adaptive averages, momentum, regression and risk calculations."""

from collections import deque
from decimal import Decimal as D
from typing import Annotated
from pydantic import Field, StrictInt, model_validator
from candlelab.domain.strategy_types import Parameters, Window
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import decimal_input, wire
from .extended import Period, FirstEMA, Rolling, TrueRange, PositiveDecimal
from .market_components import Period14
from .report_components import ContiguousWilder
from .statistics import PopulationDeviation

AtLeastTwo = Annotated[StrictInt, Field(ge=2, le=10000)]


class KamaParameters(Parameters):
    period: Window = Field(default=10, title="Janela de eficiência")
    fast: Window = Field(default=2, title="Período rápido")
    slow: Window = Field(default=30, title="Período lento")

    @model_validator(mode="after")
    def ordered(self):
        if self.fast >= self.slow:
            raise ValueError("Exija fast < slow.")
        return self


class FisherParameters(Period):
    period: Window = 10


class ConnorsParameters(Parameters):
    price_period: Window = Field(default=3, title="Período do RSI de preço")
    streak_period: Window = Field(default=2, title="Período do RSI da sequência")
    rank_period: Window = Field(default=100, title="Retornos anteriores para o rank")


class UltimateParameters(Parameters):
    short: Window = Field(default=7, title="Janela curta")
    medium: Window = Field(default=14, title="Janela intermediária")
    long: Window = Field(default=28, title="Janela longa")

    @model_validator(mode="after")
    def ordered(self):
        if not self.short < self.medium < self.long:
            raise ValueError("Exija short < medium < long.")
        return self


class ChopParameters(Parameters):
    period: AtLeastTwo = 14


class CoppockParameters(Parameters):
    long_roc: Window = Field(default=14, title="Período do ROC longo")
    short_roc: Window = Field(default=11, title="Período do ROC curto")
    smooth: Window = Field(default=10, title="Suavização WMA")

    @model_validator(mode="after")
    def ordered(self):
        if self.short_roc >= self.long_roc:
            raise ValueError("Exija short_roc < long_roc.")
        return self


class EOMParameters(Period14):
    scale: PositiveDecimal = Field(
        default="10000",
        title="Fator de escala",
        json_schema_extra={"x-decimal-exclusiveMinimum": "0", "x-decimal-maximum": "1000000000000"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.scale = wire(decimal_input(self.scale, "scale"))
        if D(self.scale) <= 0:
            raise ValueError("Exija scale positivo.")
        return self


class KSTParameters(Parameters):
    roc1: Window = Field(default=10, title="Período do ROC 1")
    roc2: Window = Field(default=15, title="Período do ROC 2")
    roc3: Window = Field(default=20, title="Período do ROC 3")
    roc4: Window = Field(default=30, title="Período do ROC 4")
    smooth1: Window = Field(default=10, title="Suavização do ROC 1 (SMA)")
    smooth2: Window = Field(default=10, title="Suavização do ROC 2 (SMA)")
    smooth3: Window = Field(default=10, title="Suavização do ROC 3 (SMA)")
    smooth4: Window = Field(default=15, title="Suavização do ROC 4 (SMA)")
    signal: Window = Field(default=9, title="Período do sinal (SMA)")

    @model_validator(mode="after")
    def ordered(self):
        if not self.roc1 < self.roc2 < self.roc3 < self.roc4:
            raise ValueError("Exija roc1 < roc2 < roc3 < roc4.")
        return self


class RegressionParameters(Parameters):
    period: AtLeastTwo = 25


class TrendParameters(RegressionParameters):
    period: AtLeastTwo = 20


class MassParameters(Parameters):
    ema_period: Window = Field(default=9, title="Período exponencial da amplitude")
    sum_period: Window = Field(default=25, title="Janela da soma")


class StrengthParameters(Parameters):
    long_period: Window = Field(default=25, title="Suavização longa")
    short_period: Window = Field(default=13, title="Suavização curta")
    signal: Window = Field(default=7, title="Período do sinal (EMA)")


class HVParameters(Period):
    period: Window = 30


def scalar(value):
    return {"value": value}


class ROCSeries:
    def __init__(self, period):
        self.rows = deque(maxlen=period + 1)

    def update(self, close):
        self.rows.append(close)
        return 100 * (close / self.rows[0] - 1) if len(self.rows) == self.rows.maxlen else None


class Kama:
    def __init__(self, p):
        self.rows, self.noise, self.period = (
            deque(maxlen=p.period + 1),
            Rolling(p.period, "sum"),
            p.period,
        )
        self.fast, self.slow = D(2) / (p.fast + 1), D(2) / (p.slow + 1)
        self.previous = self.value = None

    def update(self, c):
        self.rows.append(c.close)
        noise = self.noise.update(
            abs(c.close - self.previous) if self.previous is not None else D(0)
        )
        self.previous = c.close
        if len(self.rows) != self.rows.maxlen:
            return scalar(None)
        if self.value is None:
            self.value = c.close
        else:
            efficiency = abs(c.close - self.rows[0]) / noise if noise else D(0)
            alpha = (efficiency * (self.fast - self.slow) + self.slow) ** 2
            self.value += alpha * (c.close - self.value)
        return scalar(self.value)


class Fisher:
    def __init__(self, period):
        self.high, self.low, self.normal, self.fisher, self.started = (
            Rolling(period, "max"),
            Rolling(period, "min"),
            D(0),
            D(0),
            False,
        )

    def update(self, c):
        middle = (c.high + c.low) / 2
        high, low = self.high.update(middle), self.low.update(middle)
        previous = self.fisher if self.started else None
        if self.started:
            normalized = (
                2 * ((middle - low) / (high - low) - D(".5"))
                if high is not None and high != low
                else D(0)
            )
            self.normal = max(
                D("-.999"), min(D(".999"), D(".33") * normalized + D(".67") * self.normal)
            )
            self.fisher = ((1 + self.normal) / (1 - self.normal)).ln() / 2 + self.fisher / 2
        self.started = True
        return dict(value=self.fisher, signal=previous)


class SeriesRSI:
    def __init__(self, period):
        self.previous, self.gain, self.loss = (
            None,
            ContiguousWilder(period),
            ContiguousWilder(period),
        )

    def update(self, current):
        current = D(current)
        delta = current - self.previous if self.previous is not None else None
        self.previous = current
        gain = self.gain.update(max(delta, D(0)) if delta is not None else None)
        loss = self.loss.update(max(-delta, D(0)) if delta is not None else None)
        if gain is None or loss is None:
            return None
        return D(50) if gain + loss == 0 else 100 * gain / (gain + loss)


class Connors:
    def __init__(self, p):
        self.price, self.streak_rsi = SeriesRSI(p.price_period), SeriesRSI(p.streak_period)
        self.roc, self.rank, self.rank_period = (
            ROCSeries(1),
            deque(maxlen=p.rank_period + 1),
            p.rank_period,
        )
        self.previous, self.streak = None, D(0)

    def update(self, c):
        change = c.close - self.previous if self.previous is not None else D(0)
        self.previous = c.close
        self.streak = (
            max(self.streak, D(0)) + 1
            if change > 0
            else min(self.streak, D(0)) - 1
            if change < 0
            else D(0)
        )
        price, streak = self.price.update(c.close), self.streak_rsi.update(self.streak)
        current = self.roc.update(c.close)
        self.rank.append(current)
        rank = None
        if len(self.rank) == self.rank.maxlen and all(v is not None for v in self.rank):
            rank = 100 * D(sum(v < current for v in list(self.rank)[:-1])) / self.rank_period
        return scalar(
            (price + streak + rank) / 3
            if price is not None and streak is not None and rank is not None
            else None
        )


class Ulcer:
    def __init__(self, period):
        self.high, self.mean = Rolling(period, "max"), Rolling(period)

    def update(self, c):
        high = self.high.update(c.close)
        drawdown = 100 * (c.close / high - 1) if high is not None else None
        square = self.mean.update(drawdown**2 if drawdown is not None else None)
        return scalar(square.sqrt() if square is not None else None)


class Ultimate:
    def __init__(self, p):
        self.pressure = [Rolling(period, "sum") for period in (p.short, p.medium, p.long)]
        self.ranges = [Rolling(period, "sum") for period in (p.short, p.medium, p.long)]
        self.tr, self.previous = TrueRange(1), None

    def update(self, c):
        previous = self.previous if self.previous is not None else c.close
        self.previous = c.close
        pressure = c.close - min(c.low, previous)
        tr = self.tr.update(c)["value"]
        ratios = []
        for bp, window in zip(self.pressure, self.ranges):
            numerator, denominator = bp.update(pressure), window.update(tr)
            ratios.append(
                numerator / denominator if numerator is not None and denominator else None
            )
        return scalar(
            100 * sum(w * v for w, v in zip((4, 2, 1), ratios)) / 7
            if all(v is not None for v in ratios)
            else None
        )


class Vortex:
    def __init__(self, period):
        self.plus, self.minus, self.ranges, self.tr, self.previous = (
            Rolling(period, "sum"),
            Rolling(period, "sum"),
            Rolling(period, "sum"),
            TrueRange(1),
            None,
        )

    def update(self, c):
        plus = self.plus.update(abs(c.high - self.previous.low) if self.previous else None)
        minus = self.minus.update(abs(c.low - self.previous.high) if self.previous else None)
        tr = self.ranges.update(self.tr.update(c)["value"])
        self.previous = c
        return dict(
            plus=plus / tr if plus is not None and tr else None,
            minus=minus / tr if minus is not None and tr else None,
        )


class Choppiness:
    def __init__(self, period):
        self.high, self.low, self.total = (
            Rolling(period, "max"),
            Rolling(period, "min"),
            Rolling(period, "sum"),
        )
        self.tr, self.divisor = TrueRange(1), D(period).ln()

    def update(self, c):
        high, low, total = (
            self.high.update(c.high),
            self.low.update(c.low),
            self.total.update(self.tr.update(c)["value"]),
        )
        return scalar(
            100 * (total / (high - low)).ln() / self.divisor
            if high is not None and high != low and total
            else None
        )


class Coppock:
    def __init__(self, p):
        self.long, self.short, self.smooth = (
            ROCSeries(p.long_roc),
            ROCSeries(p.short_roc),
            Rolling(p.smooth, "wma"),
        )

    def update(self, c):
        long, short = self.long.update(c.close), self.short.update(c.close)
        return scalar(
            self.smooth.update(long + short if long is not None and short is not None else None)
        )


class Ease:
    def __init__(self, p):
        self.previous, self.smooth, self.scale = None, Rolling(p.period), D(p.scale)

    def update(self, c):
        middle = (c.high + c.low) / 2
        raw = (
            (middle - self.previous) * (c.high - c.low) / c.base_volume * self.scale
            if self.previous is not None and c.base_volume
            else None
        )
        self.previous = middle
        return scalar(self.smooth.update(raw))


class KST:
    def __init__(self, p):
        self.roc = [ROCSeries(period) for period in (p.roc1, p.roc2, p.roc3, p.roc4)]
        self.smooth = [Rolling(period) for period in (p.smooth1, p.smooth2, p.smooth3, p.smooth4)]
        self.signal = Rolling(p.signal)

    def update(self, c):
        values = [smooth.update(roc.update(c.close)) for roc, smooth in zip(self.roc, self.smooth)]
        kst = (
            sum(w * v for w, v in enumerate(values, 1))
            if all(v is not None for v in values)
            else None
        )
        return dict(value=kst, signal=self.signal.update(kst))


class LinearWindow:
    def __init__(self, period, correlation=False):
        self.rows, self.period, self.correlation = deque(maxlen=period), period, correlation
        self.center = D(period - 1) / 2
        self.x = [D(i) - self.center for i in range(period)]
        self.variance = sum(x * x for x in self.x)

    def update(self, c):
        self.rows.append(c.close)
        if len(self.rows) != self.period:
            return scalar(None)
        mean = sum(self.rows) / self.period
        centered = [price - mean for price in self.rows]
        numerator = sum(x * y for x, y in zip(self.x, centered))
        if not self.correlation:
            return scalar(mean + numerator / self.variance * self.center)
        denominator = (self.variance * sum(v * v for v in centered)).sqrt()
        return scalar(max(D(-1), min(D(1), numerator / denominator)) if denominator else None)


class Mass:
    def __init__(self, p):
        self.first, self.second, self.total = (
            FirstEMA(p.ema_period),
            FirstEMA(p.ema_period),
            Rolling(p.sum_period, "sum"),
        )

    def update(self, c):
        first = self.first.update(c.high - c.low)
        second = self.second.update(first)
        return scalar(self.total.update(first / second if second else None))


class TrueStrength:
    def __init__(self, p, scale=D(100)):
        self.scale = scale
        self.signed = [FirstEMA(p.long_period), FirstEMA(p.short_period)]
        self.absolute = [FirstEMA(p.long_period), FirstEMA(p.short_period)]
        self.signal, self.previous = FirstEMA(p.signal), None

    def update(self, c):
        numerator = c.close - self.previous if self.previous is not None else D(0)
        self.previous = c.close
        denominator = abs(numerator)
        for signed, absolute in zip(self.signed, self.absolute):
            numerator, denominator = signed.update(numerator), absolute.update(denominator)
        tsi = self.scale * numerator / denominator if denominator else None
        return dict(value=tsi, signal=self.signal.update(tsi))


class HistoricalVolatility:
    def __init__(self, period):
        self.deviation, self.period, self.previous, self.step, self.previous_time = (
            PopulationDeviation(period),
            period,
            None,
            None,
            None,
        )

    def update(self, c):
        step = c.close_time_ms - c.open_time_ms + 1
        if step <= 0 or (
            self.step is not None
            and (step != self.step or c.open_time_ms != self.previous_time + self.step)
        ):
            raise invalid(
                "interval", "Volatilidade anualizada exige candles contíguos com duração uniforme."
            )
        self.step, self.previous_time = step, c.open_time_ms
        log_return = (c.close / self.previous).ln() if self.previous is not None else None
        self.previous = c.close
        deviation = self.deviation.update(log_return)
        return scalar(
            100 * deviation * (D(365 * 86400000) / step).sqrt() if deviation is not None else None
        )
