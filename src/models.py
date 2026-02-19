"""Data models for markets, orderbooks, and arbitrage opportunities."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class ArbitrageType(str, Enum):
    INTRA_MARKET = "intra_market"       # YES + NO mispricing within a single binary market
    MULTI_OUTCOME = "multi_outcome"     # Outcome prices in a multi-outcome event don't sum to 1
    CROSS_MARKET = "cross_market"       # Related markets with inconsistent pricing


@dataclass
class Token:
    """A single outcome token in a market."""

    token_id: str
    outcome: str          # e.g. "Yes", "No", or a named outcome
    price: float          # Current midpoint / best price
    best_bid: float = 0.0
    best_ask: float = 0.0


@dataclass
class OrderBookLevel:
    """A single price level in the order book."""

    price: float
    size: float


@dataclass
class OrderBook:
    """Order book for a single token."""

    token_id: str
    bids: list[OrderBookLevel] = field(default_factory=list)
    asks: list[OrderBookLevel] = field(default_factory=list)

    @property
    def best_bid(self) -> float:
        return self.bids[0].price if self.bids else 0.0

    @property
    def best_ask(self) -> float:
        return self.asks[0].price if self.asks else 1.0

    @property
    def mid_price(self) -> float:
        if self.bids and self.asks:
            return (self.best_bid + self.best_ask) / 2
        return 0.0

    @property
    def spread(self) -> float:
        return self.best_ask - self.best_bid

    def available_liquidity_at_price(self, side: Side, price: float) -> float:
        """Total size available at or better than the given price."""
        total = 0.0
        if side == Side.BUY:
            for level in self.asks:
                if level.price <= price:
                    total += level.size
        else:
            for level in self.bids:
                if level.price >= price:
                    total += level.size
        return total


@dataclass
class Market:
    """A Polymarket prediction market (condition)."""

    condition_id: str
    question: str
    slug: str
    tokens: list[Token] = field(default_factory=list)
    active: bool = True
    closed: bool = False
    volume: float = 0.0
    liquidity: float = 0.0
    end_date: str = ""
    category: str = ""
    # Parent event grouping (for cross-market detection)
    event_slug: str = ""
    group_slug: str = ""

    @property
    def is_binary(self) -> bool:
        return len(self.tokens) == 2

    @property
    def implied_probability_sum(self) -> float:
        """Sum of all token midpoint prices. Should be ~1.0 in an efficient market."""
        return sum(t.price for t in self.tokens)


@dataclass
class ArbitrageOpportunity:
    """A detected arbitrage opportunity."""

    arb_type: ArbitrageType
    markets: list[Market]
    description: str
    expected_profit_pct: float     # Profit as a percentage of capital deployed
    expected_profit_usd: float     # Estimated USD profit for the suggested position
    suggested_position_size: float # In USD
    legs: list[TradeLeg] = field(default_factory=list)
    confidence: float = 1.0        # 0-1, how confident we are this is real arb
    risk_notes: str = ""

    @property
    def is_actionable(self) -> bool:
        return self.expected_profit_pct > 0 and len(self.legs) > 0


@dataclass
class TradeLeg:
    """One leg of an arbitrage trade."""

    market: Market
    token: Token
    side: Side
    price: float
    size: float       # In shares
    cost: float       # In USD

    @property
    def description(self) -> str:
        return (
            f"{self.side.value} {self.size:.2f} shares of "
            f"'{self.token.outcome}' @ ${self.price:.4f} "
            f"(cost: ${self.cost:.2f})"
        )


@dataclass
class ExecutionResult:
    """Result of executing a trade."""

    success: bool
    order_id: str = ""
    filled_size: float = 0.0
    filled_price: float = 0.0
    error: Optional[str] = None
