"""The trading engine: the poll loop that ties everything together."""

from __future__ import annotations

import logging
import signal
import time
from typing import Dict

from . import strategies
from .client import PolymarketClient
from .config import Config
from .models import OrderBook
from .portfolio import Portfolio
from .risk import RiskManager

logger = logging.getLogger(__name__)


class Engine:
    def __init__(self, config: Config, client: PolymarketClient | None = None):
        self.config = config
        self.client = client or PolymarketClient(config)
        self.portfolio = Portfolio.load()
        self.risk = RiskManager(config.risk, self.portfolio)
        self.strategy = strategies.create(config.strategy, config.strategy_params)
        self._stop = False

    def request_stop(self, *_args) -> None:
        logger.info("Shutdown requested; will stop after this cycle.")
        self._stop = True

    def run(self) -> None:
        signal.signal(signal.SIGINT, self.request_stop)
        signal.signal(signal.SIGTERM, self.request_stop)

        mode = "LIVE (real money)" if self.config.live else "DRY-RUN (simulated)"
        logger.info("Starting engine in %s mode, strategy=%s, markets=%s",
                    mode, self.strategy.name, self.config.markets)

        if not self.config.markets:
            logger.error("No markets configured (POLYBOT_MARKETS). Nothing to do.")
            return

        try:
            while not self._stop:
                start = time.time()
                try:
                    self._cycle()
                except Exception:  # noqa: BLE001 - never let one cycle kill the bot
                    logger.exception("Error during cycle; continuing")
                elapsed = time.time() - start
                sleep_for = max(0.0, self.config.poll_seconds - elapsed)
                self._interruptible_sleep(sleep_for)
        finally:
            self._shutdown()

    def _interruptible_sleep(self, seconds: float) -> None:
        deadline = time.time() + seconds
        while not self._stop and time.time() < deadline:
            time.sleep(min(0.5, deadline - time.time()))

    def _cycle(self) -> None:
        books: Dict[str, OrderBook] = {}
        prices: Dict[str, float] = {}
        for token_id in self.config.markets:
            book = self.client.get_order_book(token_id)
            books[token_id] = book
            if book.mid is not None:
                prices[token_id] = book.mid

        signals = self.strategy.generate_signals(books, self.portfolio)
        if signals:
            logger.info("Strategy produced %d signal(s)", len(signals))

        decision = self.risk.evaluate(signals, prices)
        for sig, why in decision.rejected:
            logger.info("Rejected %s %s %.2f@%.3f: %s",
                        sig.side.value, sig.token_id, sig.size, sig.price, why)

        if decision.halted:
            logger.warning("Risk manager halted trading: %s", decision.halt_reason)
            return

        for sig in decision.approved:
            result = self.client.place_order(sig.token_id, sig.side, sig.price, sig.size)
            if result.accepted:
                # Optimistic fill model: assume the order fills at its price.
                # In live mode you would reconcile against real fills instead.
                self.portfolio.record_fill(sig.token_id, sig.side, sig.price, sig.size)
            else:
                logger.warning("Order not accepted: %s", result.error)

        self._log_status(prices)

    def _log_status(self, prices: Dict[str, float]) -> None:
        exposure = self.portfolio.total_exposure(prices)
        upnl = self.portfolio.unrealized_pnl(prices)
        logger.info(
            "Status | exposure=%.2f USDC | realized=%.2f | daily=%.2f | unrealized=%.2f",
            exposure, self.portfolio.realized_pnl,
            self.portfolio.daily_realized_pnl, upnl,
        )

    def _shutdown(self) -> None:
        logger.info("Shutting down: cancelling resting orders and saving state.")
        try:
            self.client.cancel_all()
        finally:
            self.portfolio.save()
        logger.info("Bye.")
