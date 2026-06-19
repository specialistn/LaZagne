"""Command-line entry point: `python -m polybot ...`."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from . import __version__, strategies
from .config import Config


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def cmd_run(config: Config) -> int:
    from .engine import Engine

    if config.live:
        try:
            config.validate_for_live()
        except ValueError as exc:
            print(f"Refusing to start live trading: {exc}", file=sys.stderr)
            return 2
        # An explicit, hard-to-miss confirmation that real money is at stake.
        print("=" * 70)
        print(" LIVE TRADING ENABLED — this bot will place REAL orders with")
        print(" REAL money on Polymarket. Press Ctrl-C now to abort.")
        print("=" * 70)

    Engine(config).run()
    return 0


def cmd_markets(config: Config, search: str, limit: int) -> int:
    from .client import PolymarketClient

    client = PolymarketClient(config)
    markets = client.search_markets(term=search, limit=limit)
    if not markets:
        print("No markets found (is py-clob-client installed and the API reachable?)")
        return 1
    for m in markets:
        question = m.get("question", "?")
        tokens = m.get("tokens", [])
        print(f"\n{question}")
        for t in tokens:
            print(f"  outcome={t.get('outcome'):<8} token_id={t.get('token_id')}")
    return 0


def cmd_config(config: Config) -> int:
    print(json.dumps(config.redacted(), indent=2))
    print(f"\nAvailable strategies: {', '.join(strategies.available())}")
    if not config.live:
        print("\nMode: DRY-RUN (no real orders). Set POLYBOT_LIVE=1 to trade live.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="polybot",
        description="Automated Polymarket trading bot (dry-run by default).",
    )
    parser.add_argument("--version", action="version", version=f"polybot {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    parser.add_argument("--env-file", default=None, help="path to a .env file")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="run the trading loop")
    sub.add_parser("config", help="print resolved configuration")
    p_markets = sub.add_parser("markets", help="search markets for token IDs")
    p_markets.add_argument("--search", default="", help="filter by question text")
    p_markets.add_argument("--limit", type=int, default=25)

    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    config = Config.load(args.env_file)

    if args.command == "run":
        return cmd_run(config)
    if args.command == "markets":
        return cmd_markets(config, args.search, args.limit)
    if args.command == "config":
        return cmd_config(config)
    parser.error(f"unknown command {args.command}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
