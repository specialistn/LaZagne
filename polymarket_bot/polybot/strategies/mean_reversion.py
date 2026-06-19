"""A simple mean-reversion example strategy.

Idea: a market's mid-price is an estimate of probability. If the price drifts
notably *below* a fair value we consider the YES share cheap and buy; if it
drifts notably *above* fair value we consider it rich and sell (reduce/exit).

Fair value is either a fixed number you provide (`POLYBOT_MR_FAIR_VALUE`) or,
if unset, a rolling moving average of the observed mid-price. This is a toy
strategy meant to demonstrate the framework — it is **not** expected to be
profitable. Treat it as a starting point, not investment advice.
"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from typing import Deque, Dict, List, Optional

from ..models import OrderBook, Side, Signal
from ..portfolio import Portfolio
from .base import Strategy

logger = logging.getLogger(__name__)


class MeanReversionStrategy(Strategy):
    name = "mean_reversion"

    def __init__(self, params: Dict):
        super().__init__(params)
        self.fixed_fair: Optional[float] = params.get("fair_value")
        self.threshold: float = float(params.get("threshold", 0.05))
        self.window: int = int(params.get("window", 20))
        # Per-market rolling mid-price history for the moving-average fair value.
        self._history: Dict[str, Deque[float]] = defaultdict(
            lambda: deque(maxlen=self.window)
        )
        # Base order size in shares (notional is further constrained by risk).
        self.base_size: float = float(params.get("base_size", 10.0))

    def _fair_value(self, token_id: str, mid: float) -> Optional[float]:
        if self.fixed_fair is not None:
            return self.fixed_fair
        hist = self._history[token_id]
        hist.append(mid)
        if len(hist) < max(2, self.window // 2):
            return None  # not enough data yet
        return sum(hist) / len(hist)

    def generate_signals(
        self, books: Dict[str, OrderBook], portfolio: Portfolio
    ) -> List[Signal]:
        signals: List[Signal] = []

        for token_id, book in books.items():
            mid = book.mid
            if mid is None:
                logger.debug("No mid price for %s; skipping", token_id)
                continue

            fair = self._fair_value(token_id, mid)
            if fair is None:
                continue

            edge = fair - mid  # positive => price below fair => buy YES
            if abs(edge) < self.threshold:
                continue

            pos = portfolio.positions.get(token_id)
            held = pos.shares if pos else 0.0

            if edge > 0:
                # Price is cheap relative to fair value -> buy at the ask.
                price = book.best_ask or mid
                signals.append(Signal(
                    token_id=token_id, side=Side.BUY, price=price,
                    size=self.base_size,
                    reason=f"mid {mid:.3f} below fair {fair:.3f} by {edge:.3f}",
                ))
            else:
                # Price is rich. Only sell down to flat — this toy strategy does
                # not open shorts. If we hold nothing, do nothing.
                if held <= 0:
                    continue
                price = book.best_bid or mid
                size = min(self.base_size, held)
                signals.append(Signal(
                    token_id=token_id, side=Side.SELL, price=price, size=size,
                    reason=f"mid {mid:.3f} above fair {fair:.3f} by {-edge:.3f}",
                ))

        return signals
