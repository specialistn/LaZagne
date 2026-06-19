"""Strategy registry.

Add new strategies here so they can be selected via POLYBOT_STRATEGY.
"""

from __future__ import annotations

from typing import Dict, Type

from .base import Strategy
from .mean_reversion import MeanReversionStrategy

_REGISTRY: Dict[str, Type[Strategy]] = {
    MeanReversionStrategy.name: MeanReversionStrategy,
}


def available() -> list:
    return sorted(_REGISTRY.keys())


def create(name: str, params: Dict) -> Strategy:
    try:
        cls = _REGISTRY[name]
    except KeyError:
        raise ValueError(
            f"Unknown strategy {name!r}. Available: {', '.join(available())}"
        )
    return cls(params)
