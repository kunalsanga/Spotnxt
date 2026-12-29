# agents/tools/analysis/signals/__init__.py
"""
Signal Aggregation Module for Spotnxt AI Agent.

This module provides structured signal outputs from each analysis module,
enabling token-efficient LLM context with cross-module correlations.
"""

from .signal_schemas import (
    AggregatedSignals,
    PerformanceSignal,
    PixelSignal,
    SentimentSignal,
    CreativeSignal,
    DiagnosticSignal,
)
from .signal_aggregator import SignalAggregator

__all__ = [
    "AggregatedSignals",
    "PerformanceSignal",
    "PixelSignal",
    "SentimentSignal",
    "CreativeSignal",
    "DiagnosticSignal",
    "SignalAggregator",
]
