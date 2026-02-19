"""Market data simulator for offline testing.

Generates realistic Polymarket-like order book data with:
- Random price drift (Brownian motion)
- Varying spreads and liquidity
- Periodic injection of real arbitrage opportunities
- Configurable frequency and magnitude of mispricings
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field

from src.models import Market, OrderBook, OrderBookLevel, Token


@dataclass
class SimulatorConfig:
    num_binary_markets: int = 30
    num_multi_outcome_events: int = 5
    outcomes_per_event: int = 4
    # How often (0-1 probability per tick) to inject a real arb opportunity
    arb_injection_rate: float = 0.03
    # Magnitude of injected arb (how far below $1 the ask sum goes)
    arb_magnitude_min: float = 0.01
    arb_magnitude_max: float = 0.08
    # Price drift per tick (std dev)
    drift_sigma: float = 0.005
    # Base spread
    base_spread: float = 0.02
    # Liquidity range per level (shares)
    min_liquidity: float = 20.0
    max_liquidity: float = 500.0
    # Order book depth (number of levels)
    book_depth: int = 5


class MarketSimulator:
    """Generates and evolves simulated market data."""

    def __init__(self, config: SimulatorConfig | None = None, seed: int | None = None) -> None:
        self.config = config or SimulatorConfig()
        self.rng = random.Random(seed)
        self.tick = 0

        # Internal true probabilities for each market
        self._binary_probs: list[float] = []
        self._event_probs: list[list[float]] = []

        self.binary_markets: list[Market] = []
        self.event_groups: dict[str, list[Market]] = {}
        self.all_markets: list[Market] = []

        self._init_markets()

    def _init_markets(self) -> None:
        """Create the initial set of markets."""
        # Binary markets
        for i in range(self.config.num_binary_markets):
            prob = self.rng.uniform(0.10, 0.90)
            self._binary_probs.append(prob)

            mkt = Market(
                condition_id=f"bin_{i:03d}",
                question=f"Simulated binary market #{i}",
                slug=f"sim-binary-{i}",
                tokens=[
                    Token(token_id=f"bin_{i:03d}_yes", outcome="Yes", price=prob),
                    Token(token_id=f"bin_{i:03d}_no", outcome="No", price=1 - prob),
                ],
                active=True,
                volume=self.rng.uniform(10000, 500000),
                liquidity=self.rng.uniform(5000, 100000),
            )
            self.binary_markets.append(mkt)

        # Multi-outcome events
        for e in range(self.config.num_multi_outcome_events):
            n = self.config.outcomes_per_event
            # Generate n probabilities that sum to 1
            raw = [self.rng.random() for _ in range(n)]
            total = sum(raw)
            probs = [r / total for r in raw]
            self._event_probs.append(probs)

            event_slug = f"sim-event-{e}"
            event_markets = []
            for j, p in enumerate(probs):
                mkt = Market(
                    condition_id=f"evt_{e:02d}_{j:02d}",
                    question=f"Event {e}, Outcome {j}?",
                    slug=f"sim-event-{e}-outcome-{j}",
                    tokens=[
                        Token(token_id=f"evt_{e:02d}_{j:02d}_yes", outcome="Yes", price=p),
                        Token(token_id=f"evt_{e:02d}_{j:02d}_no", outcome="No", price=1 - p),
                    ],
                    active=True,
                    event_slug=event_slug,
                    volume=self.rng.uniform(5000, 200000),
                    liquidity=self.rng.uniform(2000, 50000),
                )
                event_markets.append(mkt)

            self.event_groups[event_slug] = event_markets

        self.all_markets = self.binary_markets + [
            m for group in self.event_groups.values() for m in group
        ]

    def advance(self) -> dict[str, OrderBook]:
        """Advance one tick: drift prices and generate order books.

        Returns a mapping of token_id -> OrderBook for all tokens.
        """
        self.tick += 1
        orderbooks: dict[str, OrderBook] = {}

        # Decide if this tick has an injected arb
        inject_binary_arb = self.rng.random() < self.config.arb_injection_rate
        inject_multi_arb = self.rng.random() < self.config.arb_injection_rate
        arb_binary_idx = self.rng.randint(0, len(self.binary_markets) - 1) if inject_binary_arb else -1
        arb_event_idx = self.rng.randint(0, len(self._event_probs) - 1) if inject_multi_arb else -1

        # Binary markets
        for i, mkt in enumerate(self.binary_markets):
            prob = self._binary_probs[i]
            # Drift
            prob += self.rng.gauss(0, self.config.drift_sigma)
            prob = max(0.02, min(0.98, prob))
            self._binary_probs[i] = prob

            if i == arb_binary_idx:
                # Inject arbitrage: make asks sum to less than 1
                magnitude = self.rng.uniform(
                    self.config.arb_magnitude_min, self.config.arb_magnitude_max
                )
                yes_ask = prob - magnitude / 2
                no_ask = (1 - prob) - magnitude / 2
            else:
                spread = self.config.base_spread * self.rng.uniform(0.5, 2.0)
                yes_ask = prob + spread / 2
                no_ask = (1 - prob) + spread / 2

            mkt.tokens[0].price = prob
            mkt.tokens[1].price = 1 - prob

            orderbooks[mkt.tokens[0].token_id] = self._make_book(
                mkt.tokens[0].token_id, prob, yes_ask
            )
            orderbooks[mkt.tokens[1].token_id] = self._make_book(
                mkt.tokens[1].token_id, 1 - prob, no_ask
            )

        # Multi-outcome events
        for e_idx, (event_slug, event_markets) in enumerate(self.event_groups.items()):
            probs = self._event_probs[e_idx]
            new_probs = []
            for j, p in enumerate(probs):
                p += self.rng.gauss(0, self.config.drift_sigma)
                p = max(0.02, min(0.98, p))
                new_probs.append(p)
            # Renormalise
            total = sum(new_probs)
            new_probs = [p / total for p in new_probs]
            self._event_probs[e_idx] = new_probs

            for j, mkt in enumerate(event_markets):
                p = new_probs[j]
                mkt.tokens[0].price = p
                mkt.tokens[1].price = 1 - p

                if e_idx == arb_event_idx:
                    # Inject arb: lower all asks so they sum < 1
                    per_outcome_discount = self.rng.uniform(
                        self.config.arb_magnitude_min,
                        self.config.arb_magnitude_max,
                    ) / len(event_markets)
                    ask = p - per_outcome_discount
                else:
                    spread = self.config.base_spread * self.rng.uniform(0.5, 2.0)
                    ask = p + spread / 2

                orderbooks[mkt.tokens[0].token_id] = self._make_book(
                    mkt.tokens[0].token_id, p, max(0.01, ask)
                )
                orderbooks[mkt.tokens[1].token_id] = self._make_book(
                    mkt.tokens[1].token_id, 1 - p, max(0.01, 1 - p + self.config.base_spread / 2)
                )

        return orderbooks

    def _make_book(self, token_id: str, mid: float, best_ask: float) -> OrderBook:
        """Generate a realistic order book around a midpoint."""
        best_bid = 2 * mid - best_ask  # Symmetric around mid
        best_bid = max(0.01, best_bid)
        best_ask = max(best_bid + 0.001, best_ask)

        bids = []
        asks = []
        for level in range(self.config.book_depth):
            size = self.rng.uniform(self.config.min_liquidity, self.config.max_liquidity)
            bid_price = round(best_bid - level * 0.01, 4)
            if bid_price > 0:
                bids.append(OrderBookLevel(price=bid_price, size=round(size, 2)))

            size = self.rng.uniform(self.config.min_liquidity, self.config.max_liquidity)
            ask_price = round(best_ask + level * 0.01, 4)
            if ask_price < 1.0:
                asks.append(OrderBookLevel(price=ask_price, size=round(size, 2)))

        bids.sort(key=lambda x: x.price, reverse=True)
        asks.sort(key=lambda x: x.price)

        return OrderBook(token_id=token_id, bids=bids, asks=asks)
