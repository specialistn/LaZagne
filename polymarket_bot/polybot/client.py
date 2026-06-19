"""Thin wrapper around Polymarket's CLOB client.

The wrapper has two jobs:

1. Provide a small, stable surface (get_markets, get_order_book, place_order,
   cancel_all) that the rest of the bot uses.
2. Support a dry-run mode that needs **no credentials and no network writes** —
   reads still hit the public API when available, but orders are simulated.

The heavy `py-clob-client` dependency is imported lazily so the bot can run in
dry-run mode (and the unit tests can run) without it installed.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from .config import Config
from .models import OrderBook, OrderResult, PriceLevel, Side

logger = logging.getLogger(__name__)


class PolymarketClient:
    def __init__(self, config: Config):
        self.config = config
        self._clob = None  # underlying py-clob-client instance, if available
        self._connect()

    # -- connection --------------------------------------------------------

    def _connect(self) -> None:
        try:
            from py_clob_client.client import ClobClient
        except ImportError:
            if self.config.live:
                raise RuntimeError(
                    "py-clob-client is required for live trading. "
                    "Install it with `pip install -r requirements.txt`."
                )
            logger.warning(
                "py-clob-client not installed; running in offline dry-run mode "
                "(order books will be empty unless the SDK is available)."
            )
            return

        kwargs = {
            "host": self.config.clob_api_url,
            "chain_id": self.config.chain_id,
        }
        if self.config.live:
            kwargs["key"] = self.config.private_key
            kwargs["signature_type"] = self.config.signature_type
            if self.config.funder_address:
                kwargs["funder"] = self.config.funder_address

        client = ClobClient(**kwargs)

        if self.config.live:
            creds = self._resolve_api_creds(client)
            if creds is not None:
                client.set_api_creds(creds)

        self._clob = client
        logger.info(
            "Connected to CLOB at %s (live=%s)",
            self.config.clob_api_url,
            self.config.live,
        )

    def _resolve_api_creds(self, client):
        from py_clob_client.clob_types import ApiCreds

        if self.config.api_key and self.config.api_secret and self.config.api_passphrase:
            return ApiCreds(
                api_key=self.config.api_key,
                api_secret=self.config.api_secret,
                api_passphrase=self.config.api_passphrase,
            )
        # Derive (or create) API credentials from the signing key.
        logger.info("Deriving CLOB API credentials from private key...")
        return client.create_or_derive_api_creds()

    # -- reads -------------------------------------------------------------

    def search_markets(self, term: str = "", limit: int = 25) -> List[dict]:
        """Return a list of market summaries, optionally filtered by `term`."""
        if self._clob is None:
            logger.warning("No CLOB connection; cannot list markets.")
            return []

        results: List[dict] = []
        term_lower = term.lower()
        cursor = ""
        # The SDK paginates; walk a few pages to find matches.
        for _ in range(20):
            resp = self._clob.get_markets(next_cursor=cursor)
            data = resp.get("data", []) if isinstance(resp, dict) else []
            for m in data:
                question = (m.get("question") or "").lower()
                if not term or term_lower in question:
                    results.append(m)
                    if len(results) >= limit:
                        return results
            cursor = resp.get("next_cursor", "") if isinstance(resp, dict) else ""
            if not cursor or cursor == "LTE=":
                break
        return results

    def get_order_book(self, token_id: str) -> OrderBook:
        if self._clob is None:
            return OrderBook(token_id=token_id)
        raw = self._clob.get_order_book(token_id)
        return self._parse_order_book(token_id, raw)

    @staticmethod
    def _parse_order_book(token_id: str, raw) -> OrderBook:
        def levels(side_list) -> List[PriceLevel]:
            out = []
            for lvl in side_list or []:
                price = float(getattr(lvl, "price", None) or lvl["price"])
                size = float(getattr(lvl, "size", None) or lvl["size"])
                out.append(PriceLevel(price=price, size=size))
            return out

        bids = levels(getattr(raw, "bids", None) or (raw.get("bids") if isinstance(raw, dict) else None))
        asks = levels(getattr(raw, "asks", None) or (raw.get("asks") if isinstance(raw, dict) else None))
        # Polymarket returns bids ascending and asks descending in some versions;
        # normalize so best bid is first (highest) and best ask is first (lowest).
        bids.sort(key=lambda l: l.price, reverse=True)
        asks.sort(key=lambda l: l.price)
        return OrderBook(token_id=token_id, bids=bids, asks=asks)

    # -- writes ------------------------------------------------------------

    def place_order(self, token_id: str, side: Side, price: float, size: float) -> OrderResult:
        if not self.config.live:
            logger.info(
                "[DRY-RUN] would place %s %.2f shares of %s @ %.3f",
                side.value, size, token_id, price,
            )
            return OrderResult(
                token_id=token_id, side=side, price=price, size=size,
                accepted=True, dry_run=True, order_id="dry-run",
            )

        try:
            from py_clob_client.clob_types import OrderArgs
            from py_clob_client.order_builder.constants import BUY, SELL

            order_args = OrderArgs(
                token_id=token_id,
                price=round(price, 3),
                size=round(size, 2),
                side=BUY if side is Side.BUY else SELL,
            )
            signed = self._clob.create_order(order_args)
            resp = self._clob.post_order(signed)
            order_id = resp.get("orderID") if isinstance(resp, dict) else None
            success = bool(resp.get("success", True)) if isinstance(resp, dict) else True
            logger.info("[LIVE] placed %s %.2f @ %.3f -> %s", side.value, size, price, order_id)
            return OrderResult(
                token_id=token_id, side=side, price=price, size=size,
                accepted=success, order_id=order_id, dry_run=False,
                error=None if success else str(resp),
            )
        except Exception as exc:  # noqa: BLE001 - surface any SDK/network error
            logger.exception("Order placement failed")
            return OrderResult(
                token_id=token_id, side=side, price=price, size=size,
                accepted=False, dry_run=False, error=str(exc),
            )

    def cancel_all(self) -> None:
        if not self.config.live or self._clob is None:
            logger.info("[DRY-RUN] would cancel all resting orders")
            return
        try:
            self._clob.cancel_all()
            logger.info("Cancelled all resting orders")
        except Exception:  # noqa: BLE001
            logger.exception("Failed to cancel all orders")
