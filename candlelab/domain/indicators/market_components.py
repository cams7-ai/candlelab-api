"""Report volume, momentum and moving-average nodes, reusable without trading rules."""

from .kernels import percentage_change

from .kernels import candle_source

from collections import deque
from decimal import Decimal as D
from pydantic import Field, model_validator
from candlelab.domain.strategy_types import Parameters, Window
from candlelab.domain.errors import invalid
from candlelab.domain.numbers import decimal_input, wire
from . import Bands
from .extended import Period, PositiveDecimal, FirstEMA, Rolling, Channel
from .smoothing import Wilder
from .kernels import EMADifference, sum_products


class Period14(Period):
    period: Window = 14


class Period13(Period):
    period: Window = 13


class Period5(Period):
    period: Window = 5


class Pair(Parameters):
    fast: Window = 12
    slow: Window = 26

    @model_validator(mode="after")
    def ordered(self):
        if self.fast >= self.slow:
            raise ValueError("Exija fast < slow.")
        return self


class ChaikinPair(Pair):
    fast: Window = 3
    slow: Window = 10


class AwesomePair(Pair):
    fast: Window = 5
    slow: Window = 34


class OscillatorParameters(Pair):
    signal: Window = 9


class TrixParameters(Period):
    period: Window = 15
    signal: Window = 9


class EnvelopeParameters(Period):
    percent: PositiveDecimal = Field(
        default="2",
        title="Distância da média (%)",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def bounded(self):
        self.percent = wire(decimal_input(self.percent, "percent"))
        if not 0 <= D(self.percent) <= 100:
            raise ValueError("Exija percent em [0,100].")
        return self


class BollingerParameters(Period):
    deviations: PositiveDecimal = Field(
        default="2", json_schema_extra={"x-decimal-minimum": "0.1", "x-decimal-maximum": "10"}
    )

    @model_validator(mode="after")
    def bounded(self):
        self.deviations = wire(decimal_input(self.deviations, "deviations"))
        if not D(".1") <= D(self.deviations) <= 10:
            raise ValueError("Exija deviations em [0.1,10].")
        return self


class AroonParameters(Period):
    period: Window = Field(default=25, title="Intervalos entre extremos (janela = período + 1)")


class AlmaParameters(Period):
    offset: PositiveDecimal = Field(
        default="0.85",
        title="Deslocamento relativo dos pesos",
        json_schema_extra={"x-decimal-minimum": "0", "x-decimal-maximum": "1"},
    )
    sigma: PositiveDecimal = Field(
        default="6",
        title="Sigma dos pesos",
        json_schema_extra={"x-decimal-exclusiveMinimum": "0", "x-decimal-maximum": "100"},
    )

    @model_validator(mode="after")
    def bounded(self):
        for key in ("offset", "sigma"):
            setattr(self, key, wire(decimal_input(getattr(self, key), key)))
        if not 0 <= D(self.offset) <= 1 or not 0 < D(self.sigma) <= 100:
            raise ValueError("Exija offset em [0,1] e sigma em (0,100].")
        return self


def value(number):
    return {"value": number}


def money_flow(c):
    return (
        (2 * c.close - c.high - c.low) / (c.high - c.low) * c.base_volume
        if c.high != c.low
        else D(0)
    )


class Accumulation:
    def __init__(self, kind):
        self.kind, self.total, self.previous = kind, D(0), None

    def update(self, c):
        previous = self.previous
        change = c.close - previous.close if previous else D(0)
        signed = D((change > 0) - (change < 0)) * c.base_volume
        self.previous = c
        if self.kind == "ADL":
            self.total += money_flow(c)
        elif self.kind == "OBV":
            self.total += signed
        elif self.kind == "PVT":
            self.total += c.base_volume * change / previous.close if previous else 0
        elif self.kind == "PERFORMANCE":
            if previous is None:
                self.total = c.close
            return value(percentage_change(c.close, self.total, factor_first=True))
        else:
            return value(signed)
        return value(self.total)


class VolumeIndex:
    def __init__(self, positive):
        self.positive, self.previous, self.index = positive, None, D(1000)

    def update(self, c):
        p = self.previous
        if p and (
            (c.base_volume > p.base_volume) if self.positive else (c.base_volume < p.base_volume)
        ):
            self.index *= c.close / p.close
            if not D("1e-100") <= self.index <= D("1e100"):
                raise invalid(
                    "indicator", "Índice de volume excede a magnitude admitida: 10^-100 a 10^100."
                )
        self.previous = c
        return value(self.index)


class Chaikin:
    def __init__(self, p):
        self.adl = Accumulation("ADL")
        self.oscillator = EMADifference(p.fast, p.slow, first_close=True)

    def update(self, c):
        total = self.adl.update(c)["value"]
        return value(self.oscillator.update(total))


class MoneyFlow:
    def __init__(self, period, mfi=False):
        self.positive, self.negative = Rolling(period, "sum"), Rolling(period, "sum")
        self.previous, self.mfi = None, mfi

    def update(self, c):
        if self.mfi:
            typical = candle_source(c, "hlc3")
            up = (
                typical * c.base_volume
                if self.previous is not None and typical > self.previous
                else D(0)
            )
            down = (
                typical * c.base_volume
                if self.previous is not None and typical < self.previous
                else D(0)
            )
            self.previous = typical
        else:
            up, down = money_flow(c), c.base_volume
        pos, neg = self.positive.update(up), self.negative.update(down)
        if pos is None:
            return value(None)
        if not self.mfi:
            return value(pos / neg if neg else None)
        return value(100 * pos / (pos + neg) if pos + neg else None)


class Volume:
    def __init__(self, period):
        self.mean = Rolling(period)

    def update(self, c):
        return dict(value=c.base_volume, mean=self.mean.update(c.base_volume))


class TakerVolume:
    def __init__(self, cumulative=False):
        self.cumulative, self.total = cumulative, D(0)

    def update(self, c):
        if not 0 <= c.taker_base_volume <= c.base_volume:
            raise invalid(
                "taker_base_volume",
                "O volume agressor comprador deve estar entre zero e o volume-base.",
            )
        delta = 2 * c.taker_base_volume - c.base_volume
        if self.cumulative:
            self.total += delta
            return value(self.total)
        return dict(buy=c.taker_base_volume, sell=c.taker_base_volume - c.base_volume, delta=delta)


class Volume24H:
    def __init__(self):
        self.rows, self.total, self.step, self.previous = deque(), D(0), None, None

    def update(self, c):
        step = c.close_time_ms - c.open_time_ms + 1
        if (
            step <= 0
            or 86400000 % step
            or (
                self.step is not None
                and (step != self.step or c.open_time_ms != self.previous + self.step)
            )
        ):
            raise invalid(
                "interval", "Volume24h exige candles contíguos com duração uniforme que divida 24h."
            )
        self.step, self.previous = step, c.open_time_ms
        amount = c.quote_volume
        self.rows.append(amount)
        self.total += amount
        if len(self.rows) > 86400000 // step:
            self.total -= self.rows.popleft()
        return value(self.total if len(self.rows) == 86400000 // step else None)


class Awesome:
    def __init__(self, p):
        self.fast, self.slow = Rolling(p.fast), Rolling(p.slow)

    def update(self, c):
        short, long = (
            self.fast.update(candle_source(c, "hl2")),
            self.slow.update(candle_source(c, "hl2")),
        )
        return value(short - long if long is not None else None)


class Balance:
    def __init__(self, period):
        self.smooth = Rolling(period)

    def update(self, c):
        return value(
            self.smooth.update((c.close - c.open) / (c.high - c.low) if c.high != c.low else None)
        )


class CMO:
    def __init__(self, period):
        self.previous, self.gain, self.loss = None, Rolling(period, "sum"), Rolling(period, "sum")

    def update(self, c):
        change = c.close - self.previous if self.previous is not None else D(0)
        self.previous = c.close
        gain, loss = self.gain.update(max(change, 0)), self.loss.update(max(-change, 0))
        return value(
            100 * (gain - loss) / (gain + loss) if gain is not None and gain + loss else None
        )


class Williams:
    def __init__(self, period):
        self.channel = Channel(period)

    def update(self, c):
        channel = self.channel.update(c)
        high, low = channel["upper"], channel["lower"]
        return value(
            -100 * (high - c.close) / (high - low) if high is not None and high != low else None
        )


class BollingerMetrics:
    def __init__(self, p):
        self.bands = Bands(p.period, p.deviations)

    def update(self, c):
        mean, lower, upper = self.bands.update(c.close)
        return dict(
            percent_b=(c.close - lower) / (upper - lower)
            if mean is not None and upper != lower
            else None,
            width_pct=100 * (upper - lower) / mean if mean else None,
        )


class AverageChain:
    def __init__(self, p, kind):
        self.nodes, self.kind = [FirstEMA(p) for _ in range(3)], kind

    def update(self, c):
        first = self.nodes[0].update(c.close)
        second = self.nodes[1].update(first)
        third = self.nodes[2].update(second)
        return value(2 * first - second if self.kind == "DEMA" else 3 * first - 3 * second + third)


class Envelope:
    def __init__(self, p):
        self.mean, self.fraction = Rolling(p.period), D(p.percent) / 100

    def update(self, c):
        mean = self.mean.update(c.close)
        return dict(
            mean=mean,
            upper=mean * (1 + self.fraction) if mean is not None else None,
            lower=mean * (1 - self.fraction) if mean is not None else None,
        )


class Force:
    def __init__(self, p):
        self.previous, self.smooth = None, FirstEMA(p)

    def update(self, c):
        change = c.close - self.previous if self.previous is not None else D(0)
        self.previous = c.close
        return value(self.smooth.update(change * c.base_volume))


class PercentageOscillator:
    def __init__(self, p, volume):
        self.fast, self.slow, self.signal, self.volume = (
            FirstEMA(p.fast),
            FirstEMA(p.slow),
            FirstEMA(p.signal),
            volume,
        )

    def update(self, c):
        raw = c.base_volume if self.volume else c.close
        fast, slow = self.fast.update(raw), self.slow.update(raw)
        oscillator = 100 * (fast - slow) / slow if slow else None
        return dict(value=oscillator, signal=self.signal.update(oscillator))


class BullBear:
    def __init__(self, p):
        self.mean = FirstEMA(p)

    def update(self, c):
        mean = self.mean.update(c.close)
        return dict(bull=c.high - mean, bear=c.low - mean)


class Smoothed:
    def __init__(self, p):
        self.mean = Wilder(p)

    def update(self, c):
        return value(self.mean.update(c.close))


class Aroon:
    def __init__(self, p):
        self.period, self.rows = p, deque(maxlen=p + 1)

    def update(self, c):
        self.rows.append((c.high, c.low))
        if len(self.rows) != self.period + 1:
            return dict(up=None, down=None, oscillator=None)
        highs, lows = zip(*reversed(self.rows))
        up = 100 * D(self.period - highs.index(max(highs))) / self.period
        down = 100 * D(self.period - lows.index(min(lows))) / self.period
        return dict(up=up, down=down, oscillator=up - down)


class DPO:
    def __init__(self, p):
        self.period, self.rows, self.mean = p, deque(maxlen=p // 2 + 2), Rolling(p)

    def update(self, c):
        self.rows.append(c.close)
        mean = self.mean.update(c.close)
        return value(
            self.rows[0] - mean if mean is not None and len(self.rows) == self.rows.maxlen else None
        )


class Trix:
    def __init__(self, p):
        self.nodes, self.signal, self.previous = (
            [FirstEMA(p.period) for _ in range(3)],
            FirstEMA(p.signal),
            None,
        )

    def update(self, c):
        current = c.close
        for node in self.nodes:
            current = node.update(current)
        trix = (
            percentage_change(current, self.previous, factor_first=True)
            if self.previous is not None
            else None
        )
        self.previous = current
        return dict(value=trix, signal=self.signal.update(trix))


class Alma:
    def __init__(self, p):
        self.rows = deque(maxlen=p.period)
        center = D(p.offset) * (p.period - 1)
        scale = D(p.period) / D(p.sigma)
        weights = [(-((D(i) - center) ** 2) / (2 * scale**2)).exp() for i in range(p.period)]
        total = sum(weights)
        self.weights = [w / total for w in weights]

    def update(self, c):
        self.rows.append(c.close)
        return value(
            sum_products(self.rows, self.weights) if len(self.rows) == self.rows.maxlen else None
        )


class AdvanceDeclineBars:
    """Counts candle bodies in a full bar window; dojis occupy a slot but get no vote."""

    def __init__(self, p):
        self.period, self.window = p.period, deque()
        self.advances = self.declines = 0

    def update(self, c):
        if len(self.window) == self.period:
            old = self.window.popleft()
            self.advances -= old > 0
            self.declines -= old < 0
        direction = (c.close > c.open) - (c.close < c.open)
        self.window.append(direction)
        self.advances += direction > 0
        self.declines += direction < 0
        if len(self.window) < self.period:
            return dict(value=None, advances=None, declines=None)
        return dict(
            value=D(self.advances) / self.declines if self.declines else None,
            advances=D(self.advances),
            declines=D(self.declines),
        )
