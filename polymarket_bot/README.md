# Polymarket Trading Bot

An automated trading bot for [Polymarket](https://polymarket.com/) prediction
markets, built on top of Polymarket's CLOB (Central Limit Order Book) API.

> ⚠️ **FINANCIAL RISK WARNING**
>
> This software places trades that can lose **real money**. Prediction markets
> are volatile and you can lose your entire balance. Automated strategies can
> fail in unexpected ways (bad fills, API outages, logic bugs).
>
> - The bot ships in **dry-run mode by default** — it simulates orders and
>   **never moves real funds** until you explicitly set `POLYBOT_LIVE=1`.
> - Start small. Test in dry-run for a long time before going live.
> - Never commit your private key or API credentials. Use the `.env` file
>   (which is git-ignored) or real environment variables.
> - You are solely responsible for any trades this bot makes and any losses
>   incurred. This software is provided "as is" with no warranty.
>
> Also confirm that automated trading on Polymarket is permitted in your
> jurisdiction and under Polymarket's Terms of Service before running live.

## Features

- Connects to the Polymarket CLOB via the official `py-clob-client`.
- **Dry-run / paper-trading mode by default** (no real money at risk).
- Pluggable strategy interface — ships with a configurable mean-reversion
  example strategy.
- Built-in risk controls: max order size, max open exposure per market,
  max total exposure, and a daily loss limit kill-switch.
- Structured logging of every decision and (simulated or real) order.
- Graceful shutdown that attempts to cancel resting orders.

## Installation

Requires Python 3.9+.

```bash
cd polymarket_bot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

Copy the example env file and fill it in:

```bash
cp .env.example .env
# edit .env
```

Key settings:

| Variable | Description | Default |
| --- | --- | --- |
| `POLYBOT_LIVE` | `1` to place **real** orders. Anything else = dry-run. | `0` (dry-run) |
| `POLYGON_PRIVATE_KEY` | Your Polygon wallet private key (only needed for live). | — |
| `CLOB_API_URL` | Polymarket CLOB host. | `https://clob.polymarket.com` |
| `CLOB_API_KEY` / `CLOB_SECRET` / `CLOB_PASSPHRASE` | API creds (auto-derived if omitted). | — |
| `POLYBOT_MARKETS` | Comma-separated token IDs (CLOB asset IDs) to trade. | — |
| `POLYBOT_MAX_ORDER_USDC` | Max size of a single order, in USDC. | `5` |
| `POLYBOT_MAX_MARKET_EXPOSURE_USDC` | Max open exposure per market. | `25` |
| `POLYBOT_MAX_TOTAL_EXPOSURE_USDC` | Max open exposure across all markets. | `100` |
| `POLYBOT_DAILY_LOSS_LIMIT_USDC` | Stop trading after this much daily loss. | `20` |
| `POLYBOT_POLL_SECONDS` | Seconds between strategy evaluations. | `15` |

## Usage

```bash
# Dry-run (default) — safe, simulates orders only
python -m polybot run

# List markets matching a search term to find token IDs
python -m polybot markets --search "election"

# Show resolved config and risk limits
python -m polybot config

# Go LIVE (real money) — only after thorough dry-run testing
POLYBOT_LIVE=1 python -m polybot run
```

## How it works

1. On each poll cycle the bot fetches the current order book for every
   configured market.
2. The active strategy looks at the book and current positions and returns a
   list of desired orders (`Signal`s).
3. The risk manager filters/clamps those signals against your configured
   limits and the daily loss kill-switch.
4. In dry-run mode the surviving orders are logged and recorded in a simulated
   portfolio; in live mode they are submitted to the CLOB.

## Writing your own strategy

Subclass `polybot.strategies.base.Strategy` and implement `generate_signals`.
See `polybot/strategies/mean_reversion.py` for a worked example. Register your
strategy in `polybot/strategies/__init__.py`.

## Disclaimer

This project is for educational purposes. It is not financial advice. Use at
your own risk.
