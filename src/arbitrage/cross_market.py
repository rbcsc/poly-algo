"""Cross-market arbitrage detection.

Polymarket hosts many markets whose outcomes are logically dependent.
For example:
  - "Will X win the primary?" and "Will X win the general election?"
    → P(general win) <= P(primary win), so price(general) should be <= price(primary).
  - "Will Bitcoin hit $100k in 2026?" vs "Will Bitcoin hit $150k in 2026?"
    → Hitting $150k implies hitting $100k, so price($150k) <= price($100k).

When these logical constraints are violated, an arbitrage exists.

This detector takes pairs of markets with known logical relationships
and checks whether their pricing is consistent.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum

from src.models import (
    ArbitrageOpportunity,
    ArbitrageType,
    Market,
    OrderBook,
    Side,
    TradeLeg,
)

logger = logging.getLogger(__name__)


class Relationship(str, Enum):
    """Logical relationship between two markets' YES outcomes."""

    IMPLIES = "implies"          # A_yes → B_yes  (A implies B, so P(A) <= P(B))
    MUTUALLY_EXCLUSIVE = "mutex" # A_yes & B_yes impossible (P(A) + P(B) <= 1)
    COMPLEMENT = "complement"    # A_yes ↔ ¬B_yes  (P(A) + P(B) = 1)


@dataclass
class MarketPair:
    """A pair of markets with a known logical relationship."""

    market_a: Market
    market_b: Market
    relationship: Relationship
    description: str = ""


@dataclass
class CrossMarketDetector:
    """Detect arbitrage from mispricing between logically related markets."""

    taker_fee: float = 0.0

    def detect(
        self,
        pairs: list[MarketPair],
        orderbooks: dict[str, OrderBook],
    ) -> list[ArbitrageOpportunity]:
        """Scan market pairs for cross-market arbitrage.

        Parameters
        ----------
        pairs : list[MarketPair]
            Pre-identified pairs of markets with known relationships.
        orderbooks : dict[str, OrderBook]
            Mapping of token_id -> OrderBook.
        """
        opportunities: list[ArbitrageOpportunity] = []

        for pair in pairs:
            opps = self._check_pair(pair, orderbooks)
            opportunities.extend(opps)

        return opportunities

    def detect_complement_markets(
        self,
        markets: list[Market],
        orderbooks: dict[str, OrderBook],
        similarity_threshold: float = 0.0,
    ) -> list[ArbitrageOpportunity]:
        """Auto-detect complement relationships among markets by name heuristics.

        Looks for markets that are logical complements (e.g., "Will X happen
        before Y?" vs "Will X happen after Y?") and checks pricing consistency.
        """
        opportunities: list[ArbitrageOpportunity] = []

        # Simple heuristic: find markets in the same event whose YES tokens
        # should logically be complements
        by_event: dict[str, list[Market]] = {}
        for m in markets:
            if m.event_slug:
                by_event.setdefault(m.event_slug, []).append(m)

        for event_slug, event_markets in by_event.items():
            if len(event_markets) != 2:
                continue

            a, b = event_markets
            if not a.tokens or not b.tokens:
                continue

            # Check if the two markets appear to be complements
            # (two binary markets in the same event with 2 markets total)
            ob_a = orderbooks.get(a.tokens[0].token_id)
            ob_b = orderbooks.get(b.tokens[0].token_id)
            if not ob_a or not ob_b:
                continue

            pair = MarketPair(
                market_a=a,
                market_b=b,
                relationship=Relationship.COMPLEMENT,
                description=f"Same event: {event_slug}",
            )
            opps = self._check_pair(pair, orderbooks)
            opportunities.extend(opps)

        return opportunities

    def _check_pair(
        self,
        pair: MarketPair,
        orderbooks: dict[str, OrderBook],
    ) -> list[ArbitrageOpportunity]:
        """Check a single pair for arbitrage based on its relationship type."""
        if pair.relationship == Relationship.IMPLIES:
            return self._check_implication(pair, orderbooks)
        elif pair.relationship == Relationship.MUTUALLY_EXCLUSIVE:
            return self._check_mutex(pair, orderbooks)
        elif pair.relationship == Relationship.COMPLEMENT:
            return self._check_complement(pair, orderbooks)
        return []

    def _check_implication(
        self,
        pair: MarketPair,
        orderbooks: dict[str, OrderBook],
    ) -> list[ArbitrageOpportunity]:
        """A implies B → P(A) <= P(B).

        If best_bid(A_YES) > best_ask(B_YES), sell A_YES and buy B_YES.
        """
        a, b = pair.market_a, pair.market_b
        if not a.tokens or not b.tokens:
            return []

        ob_a = orderbooks.get(a.tokens[0].token_id)
        ob_b = orderbooks.get(b.tokens[0].token_id)
        if not ob_a or not ob_b:
            return []

        bid_a = ob_a.best_bid  # Sell A_YES at this price
        ask_b = ob_b.best_ask  # Buy B_YES at this price

        if bid_a <= 0 or ask_b <= 0:
            return []

        # If A implies B, then P(A) <= P(B), so bid(A) should not exceed ask(B)
        spread = bid_a - ask_b
        fee = (bid_a + ask_b) * self.taker_fee
        net_profit = spread - fee

        if net_profit <= 0:
            return []

        max_shares_a = ob_a.bids[0].size if ob_a.bids else 0
        max_shares_b = ob_b.asks[0].size if ob_b.asks else 0
        executable = min(max_shares_a, max_shares_b)

        if executable <= 0:
            return []

        capital = ask_b * executable
        profit_pct = net_profit / ask_b if ask_b > 0 else 0

        return [
            ArbitrageOpportunity(
                arb_type=ArbitrageType.CROSS_MARKET,
                markets=[a, b],
                description=(
                    f"Implication violation: '{a.question}' implies "
                    f"'{b.question}', but bid(A)={bid_a:.4f} > ask(B)={ask_b:.4f}. "
                    f"Sell A_YES, buy B_YES. "
                    f"Net profit: ${net_profit:.4f}/share ({profit_pct:.2%})"
                ),
                expected_profit_pct=profit_pct,
                expected_profit_usd=net_profit * executable,
                suggested_position_size=capital,
                legs=[
                    TradeLeg(
                        market=a,
                        token=a.tokens[0],
                        side=Side.SELL,
                        price=bid_a,
                        size=executable,
                        cost=bid_a * executable,
                    ),
                    TradeLeg(
                        market=b,
                        token=b.tokens[0],
                        side=Side.BUY,
                        price=ask_b,
                        size=executable,
                        cost=ask_b * executable,
                    ),
                ],
                confidence=0.75,
                risk_notes=(
                    "Requires confidence in the implication relationship. "
                    "Verify logical dependency before trading."
                ),
            )
        ]

    def _check_mutex(
        self,
        pair: MarketPair,
        orderbooks: dict[str, OrderBook],
    ) -> list[ArbitrageOpportunity]:
        """Mutually exclusive → P(A) + P(B) <= 1.

        If best_bid(A_YES) + best_bid(B_YES) > 1, sell both.
        """
        a, b = pair.market_a, pair.market_b
        if not a.tokens or not b.tokens:
            return []

        ob_a = orderbooks.get(a.tokens[0].token_id)
        ob_b = orderbooks.get(b.tokens[0].token_id)
        if not ob_a or not ob_b:
            return []

        bid_a = ob_a.best_bid
        bid_b = ob_b.best_bid

        if bid_a <= 0 or bid_b <= 0:
            return []

        total_bids = bid_a + bid_b
        fee = total_bids * self.taker_fee
        net_proceeds = total_bids - fee

        # At most one can be YES → max payout is $1
        profit_per_pair = net_proceeds - 1.0

        if profit_per_pair <= 0:
            return []

        max_a = ob_a.bids[0].size if ob_a.bids else 0
        max_b = ob_b.bids[0].size if ob_b.bids else 0
        executable = min(max_a, max_b)

        if executable <= 0:
            return []

        profit_pct = profit_per_pair / 1.0

        return [
            ArbitrageOpportunity(
                arb_type=ArbitrageType.CROSS_MARKET,
                markets=[a, b],
                description=(
                    f"Mutex violation: '{a.question}' and '{b.question}' "
                    f"are mutually exclusive, but bid(A)+bid(B)="
                    f"{total_bids:.4f} > 1. "
                    f"Sell both YES tokens. "
                    f"Profit: ${profit_per_pair:.4f}/pair ({profit_pct:.2%})"
                ),
                expected_profit_pct=profit_pct,
                expected_profit_usd=profit_per_pair * executable,
                suggested_position_size=executable,
                legs=[
                    TradeLeg(
                        market=a,
                        token=a.tokens[0],
                        side=Side.SELL,
                        price=bid_a,
                        size=executable,
                        cost=bid_a * executable,
                    ),
                    TradeLeg(
                        market=b,
                        token=b.tokens[0],
                        side=Side.SELL,
                        price=bid_b,
                        size=executable,
                        cost=bid_b * executable,
                    ),
                ],
                confidence=0.80,
                risk_notes="Requires holding or minting YES tokens. Verify mutual exclusivity.",
            )
        ]

    def _check_complement(
        self,
        pair: MarketPair,
        orderbooks: dict[str, OrderBook],
    ) -> list[ArbitrageOpportunity]:
        """Complements → P(A) + P(B) = 1.

        If ask(A) + ask(B) < 1 → buy both.
        If bid(A) + bid(B) > 1 → sell both.
        """
        a, b = pair.market_a, pair.market_b
        if not a.tokens or not b.tokens:
            return []

        ob_a = orderbooks.get(a.tokens[0].token_id)
        ob_b = orderbooks.get(b.tokens[0].token_id)
        if not ob_a or not ob_b:
            return []

        opportunities: list[ArbitrageOpportunity] = []

        # Buy side
        ask_a = ob_a.best_ask
        ask_b = ob_b.best_ask
        if ask_a > 0 and ask_b > 0:
            total_ask = ask_a + ask_b
            fee = total_ask * self.taker_fee
            net_cost = total_ask + fee
            profit = 1.0 - net_cost

            if profit > 0:
                max_a = ob_a.asks[0].size if ob_a.asks else 0
                max_b = ob_b.asks[0].size if ob_b.asks else 0
                executable = min(max_a, max_b)

                if executable > 0:
                    opportunities.append(
                        ArbitrageOpportunity(
                            arb_type=ArbitrageType.CROSS_MARKET,
                            markets=[a, b],
                            description=(
                                f"Complement underpriced: '{a.question}' + "
                                f"'{b.question}' asks sum to {total_ask:.4f} < 1. "
                                f"Buy both for guaranteed $1 payout."
                            ),
                            expected_profit_pct=profit / net_cost,
                            expected_profit_usd=profit * executable,
                            suggested_position_size=net_cost * executable,
                            legs=[
                                TradeLeg(
                                    market=a,
                                    token=a.tokens[0],
                                    side=Side.BUY,
                                    price=ask_a,
                                    size=executable,
                                    cost=ask_a * executable,
                                ),
                                TradeLeg(
                                    market=b,
                                    token=b.tokens[0],
                                    side=Side.BUY,
                                    price=ask_b,
                                    size=executable,
                                    cost=ask_b * executable,
                                ),
                            ],
                            confidence=0.85,
                            risk_notes="Verify complement relationship. Multi-leg execution risk.",
                        )
                    )

        # Sell side
        bid_a = ob_a.best_bid
        bid_b = ob_b.best_bid
        if bid_a > 0 and bid_b > 0:
            total_bid = bid_a + bid_b
            fee = total_bid * self.taker_fee
            net_proceeds = total_bid - fee
            profit = net_proceeds - 1.0

            if profit > 0:
                max_a = ob_a.bids[0].size if ob_a.bids else 0
                max_b = ob_b.bids[0].size if ob_b.bids else 0
                executable = min(max_a, max_b)

                if executable > 0:
                    opportunities.append(
                        ArbitrageOpportunity(
                            arb_type=ArbitrageType.CROSS_MARKET,
                            markets=[a, b],
                            description=(
                                f"Complement overpriced: '{a.question}' + "
                                f"'{b.question}' bids sum to {total_bid:.4f} > 1. "
                                f"Sell both."
                            ),
                            expected_profit_pct=profit / 1.0,
                            expected_profit_usd=profit * executable,
                            suggested_position_size=executable,
                            legs=[
                                TradeLeg(
                                    market=a,
                                    token=a.tokens[0],
                                    side=Side.SELL,
                                    price=bid_a,
                                    size=executable,
                                    cost=bid_a * executable,
                                ),
                                TradeLeg(
                                    market=b,
                                    token=b.tokens[0],
                                    side=Side.SELL,
                                    price=bid_b,
                                    size=executable,
                                    cost=bid_b * executable,
                                ),
                            ],
                            confidence=0.80,
                            risk_notes="Requires holding both tokens. Verify complement relationship.",
                        )
                    )

        return opportunities
