"""Backward-compatible exports for the existing indicator primitives."""

from .smoothing import MovingAverage, Wilder
from .oscillators import MACD, RSI
from .volatility import Bands, Volatility

__all__ = ["MovingAverage", "Wilder", "MACD", "RSI", "Bands", "Volatility"]
