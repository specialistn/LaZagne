"""Strategy interface."""

from __future__ import annotations

import abc
from typing import Dict, List

from ..models import OrderBook, Signal
from ..portfolio import Portfolio


class Strategy(abc.ABC):
    """Base class for trading strategies.

    A strategy is pure decision logic: given the latest order books and the
    current portfolio, it returns the orders it *wants* to place. It must not
    place orders itself — the engine routes signals through the risk manager
    and client. This keeps strategies easy to test and impossible to bypass
    risk controls with.
    """

    name = "base"

    def __init__(self, params: Dict):
        self.params = params or {}

    @abc.abstractmethod
    def generate_signals(
        self, books: Dict[str, OrderBook], portfolio: Portfolio
    ) -> List[Signal]:
        ...
