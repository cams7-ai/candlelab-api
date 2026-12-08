"""Incremental indicator primitives; historical numerical policies are preserved."""

from .kernels import MACDKernel, RSIKernel


class RSI(RSIKernel):
    """RSI retaining the original incremental seed and scalar input policy."""


class MACD(MACDKernel):
    """SMA-seeded MACD retaining the scalar pair interface."""
