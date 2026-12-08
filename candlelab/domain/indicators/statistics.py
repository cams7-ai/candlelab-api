"""Population statistics for causal Decimal windows."""

from .extended import Rolling
from .kernels import population_deviation


class PopulationDeviation:
    def __init__(self, period):
        self.period, self.mean = period, Rolling(period)

    def update(self, value):
        mean = self.mean.update(value)
        if mean is None:
            return None
        return population_deviation(self.mean.values, mean, self.period)
