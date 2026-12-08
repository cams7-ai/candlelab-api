"""Shared average kernels; version adapters own clocks, anchors and schemas."""

from decimal import Decimal as D

from .extended import CloseAverage, Rolling


from .kernels import candle_source as candle_source


class CumulativeAverage:
    """Keep unit-weight sums distinct from weighted sums to retain rounding."""

    def __init__(self, *, variance=False):
        self.variance = variance
        self.reset()

    def reset(self):
        self.total = self.weight = self.squares = D(0)

    def update(self, value, weight=None):
        self.total += value if weight is None else value * weight
        self.weight += 1 if weight is None else weight
        if self.variance:
            self.squares += value * value * (1 if weight is None else weight)
        return self.total / self.weight if self.weight else None

    def bands(self, mean, deviations):
        if mean is None:
            return dict(value=None, upper=None, lower=None)
        deviation = max(D(0), self.squares / self.weight - mean * mean).sqrt() * deviations
        return dict(value=mean, upper=mean + deviation, lower=mean - deviation)


class Ribbon:
    """Four ordered averages, retaining each version's SMA accumulation policy."""

    def __init__(self, p, average_type="sma", *, legacy_sma=False):
        periods = {key: getattr(p, key) for key in ("short", "medium", "long", "longest")}
        if legacy_sma:
            # @1 sums the window afresh; @2 uses the public graph's running sum.
            self.readers = {
                key: CloseAverage(Rolling(period)).update for key, period in periods.items()
            }
        else:
            from .runtime import IndicatorGraph

            identifier = {
                "sma": "SMA@1",
                "ema": "EMA@3",
                "wma": "WMA@1",
                "smma": "SMMA@1",
                "vwma": "VWMA@1",
            }[average_type]
            self.graph = IndicatorGraph()
            self.readers = {
                key: self.graph.prepare(
                    identifier,
                    dict(
                        period=period,
                        **({"initialization": "first_close"} if average_type == "ema" else {}),
                    ),
                )
                for key, period in periods.items()
            }

    def update(self, candle):
        return {key: reader(candle)["value"] for key, reader in self.readers.items()}
