"""Configuration loading from environment / .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List, Optional

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv is optional at runtime
    def load_dotenv(*_args, **_kwargs):  # type: ignore
        return False


def _get_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"Environment variable {name}={raw!r} is not a number")


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"Environment variable {name}={raw!r} is not an integer")


def _get_opt_float(name: str) -> Optional[float]:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return None
    return float(raw)


@dataclass
class RiskLimits:
    max_order_usdc: float = 5.0
    max_market_exposure_usdc: float = 25.0
    max_total_exposure_usdc: float = 100.0
    daily_loss_limit_usdc: float = 20.0


@dataclass
class Config:
    live: bool = False
    private_key: Optional[str] = None
    clob_api_url: str = "https://clob.polymarket.com"
    chain_id: int = 137
    api_key: Optional[str] = None
    api_secret: Optional[str] = None
    api_passphrase: Optional[str] = None
    signature_type: int = 0
    funder_address: Optional[str] = None

    markets: List[str] = field(default_factory=list)
    strategy: str = "mean_reversion"
    poll_seconds: int = 15

    # Strategy params are kept generic so each strategy can read what it needs.
    strategy_params: dict = field(default_factory=dict)

    risk: RiskLimits = field(default_factory=RiskLimits)

    @classmethod
    def load(cls, env_file: Optional[str] = None) -> "Config":
        load_dotenv(env_file)  # loads .env from cwd if present

        markets_raw = os.getenv("POLYBOT_MARKETS", "")
        markets = [m.strip() for m in markets_raw.split(",") if m.strip()]

        strategy_params = {
            "fair_value": _get_opt_float("POLYBOT_MR_FAIR_VALUE"),
            "threshold": _get_float("POLYBOT_MR_THRESHOLD", 0.05),
            "window": _get_int("POLYBOT_MR_WINDOW", 20),
        }

        return cls(
            live=os.getenv("POLYBOT_LIVE", "0").strip() == "1",
            private_key=os.getenv("POLYGON_PRIVATE_KEY") or None,
            clob_api_url=os.getenv("CLOB_API_URL", "https://clob.polymarket.com"),
            chain_id=_get_int("CLOB_CHAIN_ID", 137),
            api_key=os.getenv("CLOB_API_KEY") or None,
            api_secret=os.getenv("CLOB_SECRET") or None,
            api_passphrase=os.getenv("CLOB_PASSPHRASE") or None,
            signature_type=_get_int("CLOB_SIGNATURE_TYPE", 0),
            funder_address=os.getenv("CLOB_FUNDER_ADDRESS") or None,
            markets=markets,
            strategy=os.getenv("POLYBOT_STRATEGY", "mean_reversion"),
            poll_seconds=_get_int("POLYBOT_POLL_SECONDS", 15),
            strategy_params=strategy_params,
            risk=RiskLimits(
                max_order_usdc=_get_float("POLYBOT_MAX_ORDER_USDC", 5.0),
                max_market_exposure_usdc=_get_float(
                    "POLYBOT_MAX_MARKET_EXPOSURE_USDC", 25.0
                ),
                max_total_exposure_usdc=_get_float(
                    "POLYBOT_MAX_TOTAL_EXPOSURE_USDC", 100.0
                ),
                daily_loss_limit_usdc=_get_float(
                    "POLYBOT_DAILY_LOSS_LIMIT_USDC", 20.0
                ),
            ),
        )

    def validate_for_live(self) -> None:
        """Raise if the config is not safe/complete enough to trade live."""
        if not self.private_key:
            raise ValueError(
                "POLYBOT_LIVE=1 but POLYGON_PRIVATE_KEY is not set. Refusing to "
                "start live trading without a signing key."
            )
        if not self.markets:
            raise ValueError("No markets configured (POLYBOT_MARKETS is empty).")

    def redacted(self) -> dict:
        """A dict view safe for logging (no secrets)."""

        def mask(v: Optional[str]) -> Optional[str]:
            if not v:
                return None
            return f"***{v[-4:]}" if len(v) > 4 else "***"

        return {
            "live": self.live,
            "clob_api_url": self.clob_api_url,
            "chain_id": self.chain_id,
            "private_key": mask(self.private_key),
            "api_key": mask(self.api_key),
            "signature_type": self.signature_type,
            "funder_address": self.funder_address,
            "markets": self.markets,
            "strategy": self.strategy,
            "poll_seconds": self.poll_seconds,
            "strategy_params": self.strategy_params,
            "risk": vars(self.risk),
        }
