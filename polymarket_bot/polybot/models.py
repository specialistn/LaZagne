"""Core data types shared across the bot."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class PriceLevel:
    price: float  # probability, 0..1
    size: float   # shares available


@dataclass
class OrderBook:
    """A snapshot of one market's order book.

    `bids` are sorted best (highest) first, `asks` best (lowest) first.
    """

    token_id: str
    bids: List[PriceLevel] = field(default_factory=list)
    asks: List[PriceLevel] = field(default_factory=list)

    @property
    def best_bid(self) -> Optional[float]:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> Optional[float]:
        return self.asks[0].price if self.asks else None

    @property
    def mid(self) -> Optional[float]:
        bb, ba = self.best_bid, self.best_ask
        if bb is None or ba is None:
            return None
        return (bb + ba) / 2.0

    @property
    def spread(self) -> Optional[float]:
        bb, ba = self.best_bid, self.best_ask
        if bb is None or ba is None:
            return None
        return ba - bb


@dataclass
class Signal:
    """A desired order produced by a strategy.

    `size` is in shares; price is a probability between 0 and 1. A Polymarket
    "share" pays out 1 USDC if the outcome resolves YES, so notional USDC for a
    buy is roughly `price * size`.
    """

    token_id: str
    side: Side
    price: float
    size: float
    reason: str = ""

    @property
    def notional_usdc(self) -> float:
        # Cost basis / capital at risk for the order.
        if self.side is Side.BUY:
            return self.price * self.size
        # Selling shares we hold frees capital; for exposure accounting we use
        # the value of the shares being sold.
        return self.price * self.size


@dataclass
class Position:
    token_id: str
    shares: float = 0.0       # net shares held (can be negative if short)
    avg_price: float = 0.0    # average entry price (probability)

    @property
    def cost_basis(self) -> float:
        return abs(self.shares) * self.avg_price

    def market_value(self, price: float) -> float:
        return self.shares * price

    def apply_fill(self, side: Side, price: float, size: float) -> float:
        """Update the position with a fill. Returns realized PnL from the fill."""
        realized = 0.0
        signed = size if side is Side.BUY else -size
        new_shares = self.shares + signed

        if self.shares == 0 or (self.shares > 0) == (signed > 0):
            # Opening or increasing in the same direction: blend avg price.
            total_cost = self.cost_basis + abs(signed) * price
            self.avg_price = total_cost / abs(new_shares) if new_shares != 0 else 0.0
        else:
            # Reducing or flipping: realize PnL on the closed portion.
            closing = min(abs(signed), abs(self.shares))
            if self.shares > 0:  # we were long, now selling
                realized = closing * (price - self.avg_price)
            else:                # we were short, now buying back
                realized = closing * (self.avg_price - price)
            if abs(signed) > abs(self.shares):
                # Flipped direction; remainder opens a new position at `price`.
                self.avg_price = price
            # else avg_price unchanged for the residual same-direction holding.

        self.shares = new_shares
        if self.shares == 0:
            self.avg_price = 0.0
        return realized


@dataclass
class OrderResult:
    token_id: str
    side: Side
    price: float
    size: float
    accepted: bool
    order_id: Optional[str] = None
    dry_run: bool = True
    error: Optional[str] = None
