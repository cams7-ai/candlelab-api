"""Incremental indicator primitives; historical numerical policies are preserved."""

from .kernels import SmoothingKernel, WilderKernel


class Wilder(WilderKernel):
    """Wilder smoothing with the historical running-sum seed."""


class MovingAverage(SmoothingKernel):
    def __init__(self, window, exponential=False):
        super().__init__(window, exponential)
