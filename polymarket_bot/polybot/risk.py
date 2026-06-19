"""Risk management: clamps and rejects strategy signals against configured limits.

The risk manager is intentionally conservative. It is the last line of defense
between a strategy (which may be buggy) and real money, so when in doubt it
shrinks or drops an order rather than letting it through.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .config import RiskLimits
from .models import Side, Signal
from .portfolio import Portfolio

logger = logging.getLogger(__name__)


@dataclass
class RiskDecision:
    approved: List[Signal]
    rejected: List[Tuple[Signal, str]]
    halted: bool = False
    halt_reason: Optional[str] = None


class RiskManager:
    def __init__(self, limits: RiskLimits, portfolio: Portfolio):
        self.limits = limits
        self.portfolio = portfolio

    def daily_loss_breached(self) -> bool:
        # daily_realized_pnl is negative when we are losing money.
        return self.portfolio.daily_realized_pnl <= -abs(self.limits.daily_loss_limit_usdc)

    def evaluate(self, signals: List[Signal], prices: Dict[str, float]) -> RiskDecision:
        if self.daily_loss_breached():
            reason = (
                f"Daily loss limit hit "
                f"({self.portfolio.daily_realized_pnl:+.2f} USDC <= "
                f"-{abs(self.limits.daily_loss_limit_usdc):.2f}). "
                "Halting new orders for the day."
            )
            logger.error(reason)
            return RiskDecision(approved=[], rejected=[(s, reason) for s in signals],
                                halted=True, halt_reason=reason)

        approved: List[Signal] = []
        rejected: List[Tuple[Signal, str]] = []

        # Track projected exposure as we approve orders this cycle.
        projected_total = self.portfolio.total_exposure(prices)
        projected_market: Dict[str, float] = {}

        for sig in signals:
            ok, adjusted, why = self._check_signal(
                sig, prices, projected_total, projected_market
            )
            if not ok or adjusted is None:
                rejected.append((sig, why))
                continue

            # Selling to reduce an existing position lowers exposure; only
            # count exposure growth for orders that increase a position.
            added = self._exposure_delta(adjusted, prices)
            projected_total += max(0.0, added)
            projected_market[adjusted.token_id] = (
                projected_market.get(adjusted.token_id, 0.0) + max(0.0, added)
            )
            approved.append(adjusted)
            if why:
                logger.info("Adjusted order for %s: %s", adjusted.token_id, why)

        return RiskDecision(approved=approved, rejected=rejected)

    def _exposure_delta(self, sig: Signal, prices: Dict[str, float]) -> float:
        """How much this order increases absolute exposure, in USDC.

        Reducing/closing a position yields a negative or zero delta.
        """
        pos = self.portfolio.positions.get(sig.token_id)
        current_shares = pos.shares if pos else 0.0
        signed = sig.size if sig.side is Side.BUY else -sig.size
        price = prices.get(sig.token_id, sig.price)
        new_shares = current_shares + signed
        return (abs(new_shares) - abs(current_shares)) * price

    def _check_signal(
        self,
        sig: Signal,
        prices: Dict[str, float],
        projected_total: float,
        projected_market: Dict[str, float],
    ) -> Tuple[bool, Optional[Signal], str]:
        if sig.size <= 0:
            return False, None, "non-positive size"
        if not (0.0 < sig.price < 1.0):
            return False, None, f"price {sig.price} outside (0,1)"

        notes: List[str] = []
        size = sig.size
        price = sig.price

        # 1) Per-order notional cap.
        order_notional = price * size
        if order_notional > self.limits.max_order_usdc:
            size = self.limits.max_order_usdc / price
            notes.append(f"clamped to max order {self.limits.max_order_usdc} USDC")

        adjusted = Signal(sig.token_id, sig.side, price, size, sig.reason)
        delta = self._exposure_delta(adjusted, prices)

        # Orders that only reduce exposure (closing/selling) skip the exposure
        # ceilings — we always want to be able to de-risk.
        if delta <= 0:
            if size <= 0:
                return False, None, "size rounds to zero after clamping"
            return True, adjusted, "; ".join(notes)

        # 2) Per-market exposure cap.
        market_used = (
            self.portfolio.market_exposure(sig.token_id, prices.get(sig.token_id, price))
            + projected_market.get(sig.token_id, 0.0)
        )
        market_room = self.limits.max_market_exposure_usdc - market_used
        if market_room <= 0:
            return False, None, "per-market exposure limit reached"
        if delta > market_room:
            size = max(0.0, size * (market_room / delta))
            notes.append("clamped to per-market exposure limit")

        # 3) Total exposure cap.
        total_room = self.limits.max_total_exposure_usdc - projected_total
        if total_room <= 0:
            return False, None, "total exposure limit reached"
        recomputed = Signal(sig.token_id, sig.side, price, size, sig.reason)
        delta = self._exposure_delta(recomputed, prices)
        if delta > total_room:
            size = max(0.0, size * (total_room / delta))
            notes.append("clamped to total exposure limit")

        if size <= 0 or price * size < 0.01:
            return False, None, "size rounds to zero after risk clamping"

        return True, Signal(sig.token_id, sig.side, price, round(size, 2), sig.reason), "; ".join(notes)
