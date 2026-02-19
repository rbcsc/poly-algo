"""Application configuration loaded from environment variables."""

import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class PolymarketConfig:
    """Polymarket API connection settings."""

    private_key: str = field(default_factory=lambda: os.getenv("PRIVATE_KEY", ""))
    chain_id: int = field(
        default_factory=lambda: int(os.getenv("CHAIN_ID", "137"))
    )
    funder_address: str = field(
        default_factory=lambda: os.getenv("FUNDER_ADDRESS", "")
    )
    signature_type: int = field(
        default_factory=lambda: int(os.getenv("SIGNATURE_TYPE", "0"))
    )
    clob_api_url: str = field(
        default_factory=lambda: os.getenv(
            "CLOB_API_URL", "https://clob.polymarket.com"
        )
    )
    gamma_api_url: str = field(
        default_factory=lambda: os.getenv(
            "GAMMA_API_URL", "https://gamma-api.polymarket.com"
        )
    )


@dataclass
class TradingConfig:
    """Trading strategy parameters."""

    min_profit_threshold: float = field(
        default_factory=lambda: float(os.getenv("MIN_PROFIT_THRESHOLD", "0.50"))
    )
    max_position_size: float = field(
        default_factory=lambda: float(os.getenv("MAX_POSITION_SIZE", "100.00"))
    )
    live_trading: bool = field(
        default_factory=lambda: os.getenv("LIVE_TRADING", "false").lower() == "true"
    )
    scan_interval: int = field(
        default_factory=lambda: int(os.getenv("SCAN_INTERVAL", "10"))
    )
    slippage_tolerance: float = field(
        default_factory=lambda: float(os.getenv("SLIPPAGE_TOLERANCE", "0.02"))
    )


@dataclass
class AppConfig:
    """Top-level application configuration."""

    polymarket: PolymarketConfig = field(default_factory=PolymarketConfig)
    trading: TradingConfig = field(default_factory=TradingConfig)


def load_config() -> AppConfig:
    """Load and return the full application configuration."""
    return AppConfig()
