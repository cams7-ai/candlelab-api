"""Population statistics for causal Decimal windows."""

from .extended import Rolling


class PopulationDeviation:
    def __init__(self, period):
        self.period, self.mean = period, Rolling(period)

    def update(self, value):
        mean = self.mean.update(value)
        if mean is None:
            return None
        variance = sum((v - mean) ** 2 for v in self.mean.values) / self.period
        return variance.sqrt()
