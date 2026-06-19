"""Tracks positions, exposure and realized/unrealized PnL.

In dry-run mode fills are assumed to occur at the signal price (an optimistic
but simple model). In live mode you would reconcile against actual fills from
the exchange; that reconciliation hook is left as `record_fill` so the same
accounting is used in both modes.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Optional

from .models import Position, Side

logger = logging.getLogger(__name__)


@dataclass
class Portfolio:
    positions: Dict[str, Position] = field(default_factory=dict)
    realized_pnl: float = 0.0
    # Realized PnL accumulated within the current calendar day (UTC).
    daily_realized_pnl: float = 0.0
    _day: str = field(default_factory=lambda: date.today().isoformat())
    state_path: Optional[str] = "polybot_state.json"

    def position(self, token_id: str) -> Position:
        return self.positions.setdefault(token_id, Position(token_id=token_id))

    def record_fill(self, token_id: str, side: Side, price: float, size: float) -> None:
        self._roll_day_if_needed()
        pos = self.position(token_id)
        realized = pos.apply_fill(side, price, size)
        self.realized_pnl += realized
        self.daily_realized_pnl += realized
        if realized:
            logger.info("Realized PnL on %s: %+.4f USDC", token_id, realized)
        self.save()

    def market_exposure(self, token_id: str, price: float) -> float:
        """Absolute capital at risk in one market, in USDC."""
        pos = self.positions.get(token_id)
        if pos is None:
            return 0.0
        return abs(pos.shares) * price

    def total_exposure(self, prices: Dict[str, float]) -> float:
        total = 0.0
        for tid, pos in self.positions.items():
            price = prices.get(tid, pos.avg_price)
            total += abs(pos.shares) * price
        return total

    def unrealized_pnl(self, prices: Dict[str, float]) -> float:
        total = 0.0
        for tid, pos in self.positions.items():
            price = prices.get(tid)
            if price is None:
                continue
            total += pos.market_value(price) - pos.shares * pos.avg_price
        return total

    def _roll_day_if_needed(self) -> None:
        today = date.today().isoformat()
        if today != self._day:
            logger.info(
                "New trading day (%s). Resetting daily PnL (was %+.4f).",
                today, self.daily_realized_pnl,
            )
            self._day = today
            self.daily_realized_pnl = 0.0

    # -- persistence -------------------------------------------------------

    def save(self) -> None:
        if not self.state_path:
            return
        data = {
            "day": self._day,
            "realized_pnl": self.realized_pnl,
            "daily_realized_pnl": self.daily_realized_pnl,
            "positions": {
                tid: {"shares": p.shares, "avg_price": p.avg_price}
                for tid, p in self.positions.items()
            },
        }
        tmp = f"{self.state_path}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp, self.state_path)

    @classmethod
    def load(cls, state_path: str = "polybot_state.json") -> "Portfolio":
        pf = cls(state_path=state_path)
        if not os.path.exists(state_path):
            return pf
        try:
            with open(state_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            pf._day = data.get("day", pf._day)
            pf.realized_pnl = data.get("realized_pnl", 0.0)
            pf.daily_realized_pnl = data.get("daily_realized_pnl", 0.0)
            for tid, p in data.get("positions", {}).items():
                pf.positions[tid] = Position(
                    token_id=tid,
                    shares=p.get("shares", 0.0),
                    avg_price=p.get("avg_price", 0.0),
                )
            pf._roll_day_if_needed()
            logger.info("Loaded portfolio state from %s", state_path)
        except (json.JSONDecodeError, OSError):
            logger.warning("Could not read state file %s; starting fresh.", state_path)
        return pf
