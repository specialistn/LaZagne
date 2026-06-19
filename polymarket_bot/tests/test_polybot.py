"""Tests for the bot's accounting and risk logic (no network / no SDK needed)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from polybot.config import RiskLimits
from polybot.models import OrderBook, Position, PriceLevel, Side, Signal
from polybot.portfolio import Portfolio
from polybot.risk import RiskManager
from polybot.strategies.mean_reversion import MeanReversionStrategy


class TestPositionAccounting(unittest.TestCase):
    def test_open_and_close_long_realizes_pnl(self):
        pos = Position(token_id="t")
        self.assertEqual(pos.apply_fill(Side.BUY, 0.40, 100), 0.0)
        self.assertAlmostEqual(pos.avg_price, 0.40)
        self.assertEqual(pos.shares, 100)
        # Sell half at 0.50 -> realize 50 * (0.50-0.40) = 5.0
        realized = pos.apply_fill(Side.SELL, 0.50, 50)
        self.assertAlmostEqual(realized, 5.0)
        self.assertEqual(pos.shares, 50)
        self.assertAlmostEqual(pos.avg_price, 0.40)

    def test_averaging_up(self):
        pos = Position(token_id="t")
        pos.apply_fill(Side.BUY, 0.40, 100)
        pos.apply_fill(Side.BUY, 0.60, 100)
        self.assertEqual(pos.shares, 200)
        self.assertAlmostEqual(pos.avg_price, 0.50)

    def test_flip_long_to_short(self):
        pos = Position(token_id="t")
        pos.apply_fill(Side.BUY, 0.40, 100)
        realized = pos.apply_fill(Side.SELL, 0.50, 150)
        # Close 100 @ +0.10 = 10.0, remaining 50 short opened at 0.50
        self.assertAlmostEqual(realized, 10.0)
        self.assertEqual(pos.shares, -50)
        self.assertAlmostEqual(pos.avg_price, 0.50)


class TestRiskManager(unittest.TestCase):
    def setUp(self):
        self.limits = RiskLimits(
            max_order_usdc=5.0,
            max_market_exposure_usdc=25.0,
            max_total_exposure_usdc=100.0,
            daily_loss_limit_usdc=20.0,
        )
        self.pf = Portfolio(state_path=None)
        self.rm = RiskManager(self.limits, self.pf)

    def test_per_order_notional_clamp(self):
        # 100 shares @ 0.50 = 50 USDC, over the 5 USDC per-order cap.
        sig = Signal("t", Side.BUY, 0.50, 100)
        decision = self.rm.evaluate([sig], {"t": 0.50})
        self.assertEqual(len(decision.approved), 1)
        approved = decision.approved[0]
        self.assertLessEqual(approved.price * approved.size, 5.0 + 1e-6)

    def test_rejects_out_of_range_price(self):
        decision = self.rm.evaluate([Signal("t", Side.BUY, 1.5, 10)], {"t": 0.5})
        self.assertEqual(len(decision.approved), 0)
        self.assertEqual(len(decision.rejected), 1)

    def test_daily_loss_halt(self):
        self.pf.daily_realized_pnl = -25.0  # beyond the 20 USDC limit
        decision = self.rm.evaluate([Signal("t", Side.BUY, 0.5, 1)], {"t": 0.5})
        self.assertTrue(decision.halted)
        self.assertEqual(len(decision.approved), 0)

    def test_sell_to_reduce_bypasses_exposure_caps(self):
        # Hold a big long; a sell that reduces it should always be allowed.
        self.pf.position("t").apply_fill(Side.BUY, 0.5, 200)
        sig = Signal("t", Side.SELL, 0.5, 50)
        decision = self.rm.evaluate([sig], {"t": 0.5})
        self.assertEqual(len(decision.approved), 1)

    def test_total_exposure_cap(self):
        # Pre-load near the total cap, then a new buy should be clamped/rejected.
        self.pf.position("a").apply_fill(Side.BUY, 1.0, 99)  # ~99 USDC exposure
        sig = Signal("b", Side.BUY, 0.5, 100)  # wants ~50 USDC more
        decision = self.rm.evaluate([sig], {"a": 1.0, "b": 0.5})
        total = self.pf.total_exposure({"a": 1.0, "b": 0.5})
        for s in decision.approved:
            total += s.price * s.size
        self.assertLessEqual(total, self.limits.max_total_exposure_usdc + 1e-6)


class TestMeanReversion(unittest.TestCase):
    def _book(self, token, bid, ask):
        return OrderBook(token, [PriceLevel(bid, 1000)], [PriceLevel(ask, 1000)])

    def test_buys_when_below_fixed_fair(self):
        strat = MeanReversionStrategy({"fair_value": 0.60, "threshold": 0.05})
        books = {"t": self._book("t", 0.49, 0.51)}  # mid 0.50, fair 0.60
        sigs = strat.generate_signals(books, Portfolio(state_path=None))
        self.assertEqual(len(sigs), 1)
        self.assertEqual(sigs[0].side, Side.BUY)

    def test_no_signal_within_threshold(self):
        strat = MeanReversionStrategy({"fair_value": 0.52, "threshold": 0.05})
        books = {"t": self._book("t", 0.49, 0.51)}  # mid 0.50, within 0.05
        sigs = strat.generate_signals(books, Portfolio(state_path=None))
        self.assertEqual(sigs, [])

    def test_sell_only_when_holding(self):
        strat = MeanReversionStrategy({"fair_value": 0.40, "threshold": 0.05})
        books = {"t": self._book("t", 0.49, 0.51)}  # mid 0.50, fair 0.40 -> rich
        pf = Portfolio(state_path=None)
        # No holdings -> no short selling in this toy strategy.
        self.assertEqual(strat.generate_signals(books, pf), [])
        # With holdings -> a sell is produced.
        pf.position("t").apply_fill(Side.BUY, 0.30, 100)
        sigs = strat.generate_signals(books, pf)
        self.assertEqual(len(sigs), 1)
        self.assertEqual(sigs[0].side, Side.SELL)


if __name__ == "__main__":
    unittest.main()
