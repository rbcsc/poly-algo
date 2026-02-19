"""Tests for arbitrage detection logic."""

import sys
import os

# Ensure project root is on the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.models import Market, OrderBook, OrderBookLevel, Token
from src.arbitrage.intra_market import IntraMarketDetector
from src.arbitrage.multi_outcome import MultiOutcomeDetector
from src.arbitrage.cross_market import (
    CrossMarketDetector,
    MarketPair,
    Relationship,
)
from src.arbitrage.detector import ArbitrageDetector


# ---------------------------------------------------------------------------
# Helper factories
# ---------------------------------------------------------------------------

def make_token(token_id: str, outcome: str, price: float = 0.5) -> Token:
    return Token(token_id=token_id, outcome=outcome, price=price)


def make_binary_market(
    condition_id: str = "cond1",
    question: str = "Will it happen?",
    yes_price: float = 0.5,
    no_price: float = 0.5,
    event_slug: str = "",
) -> Market:
    return Market(
        condition_id=condition_id,
        question=question,
        slug=condition_id,
        tokens=[
            make_token(f"{condition_id}_yes", "Yes", yes_price),
            make_token(f"{condition_id}_no", "No", no_price),
        ],
        event_slug=event_slug,
    )


def make_orderbook(
    token_id: str,
    bids: list[tuple[float, float]],
    asks: list[tuple[float, float]],
) -> OrderBook:
    return OrderBook(
        token_id=token_id,
        bids=[OrderBookLevel(price=p, size=s) for p, s in bids],
        asks=[OrderBookLevel(price=p, size=s) for p, s in asks],
    )


# ===========================================================================
# Intra-market tests
# ===========================================================================

class TestIntraMarketDetector:

    def test_no_arb_when_prices_sum_to_one(self):
        """When asks sum to exactly 1.0, no arbitrage exists."""
        detector = IntraMarketDetector(taker_fee=0.0)
        market = make_binary_market()
        orderbooks = {
            "cond1_yes": make_orderbook("cond1_yes", [(0.49, 100)], [(0.51, 100)]),
            "cond1_no": make_orderbook("cond1_no", [(0.48, 100)], [(0.49, 100)]),
        }
        # asks: 0.51 + 0.49 = 1.00 → no profit
        opps = detector.detect(market, orderbooks)
        assert len(opps) == 0

    def test_buy_both_arb(self):
        """When asks sum to less than 1.0, buying both yields profit."""
        detector = IntraMarketDetector(taker_fee=0.0)
        market = make_binary_market()
        orderbooks = {
            "cond1_yes": make_orderbook("cond1_yes", [(0.44, 100)], [(0.45, 50)]),
            "cond1_no": make_orderbook("cond1_no", [(0.44, 100)], [(0.46, 80)]),
        }
        # asks: 0.45 + 0.46 = 0.91 < 1.0 → profit of 0.09/share
        opps = detector.detect(market, orderbooks)
        assert len(opps) >= 1

        opp = opps[0]
        assert opp.expected_profit_pct > 0
        assert opp.expected_profit_usd > 0
        # Executable size is min(50, 80) = 50
        assert opp.legs[0].size == 50
        assert opp.legs[1].size == 50

    def test_buy_both_arb_with_fee(self):
        """Fee can eliminate a slim arbitrage."""
        detector = IntraMarketDetector(taker_fee=0.02)
        market = make_binary_market()
        orderbooks = {
            # asks sum to 0.99 → 1% gap, but 2% fee wipes it out
            "cond1_yes": make_orderbook("cond1_yes", [(0.49, 100)], [(0.50, 100)]),
            "cond1_no": make_orderbook("cond1_no", [(0.48, 100)], [(0.49, 100)]),
        }
        opps = detector.detect(market, orderbooks)
        assert len(opps) == 0

    def test_sell_both_arb(self):
        """When bids sum to more than 1.0, selling both yields profit."""
        detector = IntraMarketDetector(taker_fee=0.0)
        market = make_binary_market()
        orderbooks = {
            "cond1_yes": make_orderbook("cond1_yes", [(0.56, 40)], [(0.58, 100)]),
            "cond1_no": make_orderbook("cond1_no", [(0.55, 60)], [(0.57, 100)]),
        }
        # bids: 0.56 + 0.55 = 1.11 > 1.0 → profit of 0.11/pair
        opps = detector.detect(market, orderbooks)
        sell_opps = [o for o in opps if o.legs[0].side.value == "SELL"]
        assert len(sell_opps) >= 1
        assert sell_opps[0].expected_profit_pct > 0

    def test_skips_non_binary_market(self):
        """Non-binary markets are ignored."""
        detector = IntraMarketDetector()
        market = Market(
            condition_id="c", question="q", slug="s",
            tokens=[make_token("t1", "A"), make_token("t2", "B"), make_token("t3", "C")],
        )
        opps = detector.detect(market, {})
        assert opps == []

    def test_skips_empty_orderbook(self):
        """Markets with no order book data are skipped."""
        detector = IntraMarketDetector()
        market = make_binary_market()
        opps = detector.detect(market, {})
        assert opps == []


# ===========================================================================
# Multi-outcome tests
# ===========================================================================

class TestMultiOutcomeDetector:

    def _make_event_markets(self, ask_prices: list[float]) -> tuple[list[Market], dict[str, OrderBook]]:
        """Create N markets representing N mutually-exclusive outcomes."""
        markets = []
        orderbooks = {}
        for i, ask_price in enumerate(ask_prices):
            mkt = Market(
                condition_id=f"mo_{i}",
                question=f"Outcome {i}?",
                slug=f"mo_{i}",
                tokens=[
                    make_token(f"mo_{i}_yes", "Yes", ask_price),
                    make_token(f"mo_{i}_no", "No", 1 - ask_price),
                ],
                event_slug="test-event",
            )
            markets.append(mkt)
            orderbooks[f"mo_{i}_yes"] = make_orderbook(
                f"mo_{i}_yes",
                bids=[(ask_price - 0.02, 100)],
                asks=[(ask_price, 100)],
            )
        return markets, orderbooks

    def test_buy_all_arb(self):
        """When ask prices across outcomes sum to less than 1, buy all."""
        # 3 outcomes at 0.25 each → sum = 0.75 < 1.0
        markets, obs = self._make_event_markets([0.25, 0.25, 0.25])
        detector = MultiOutcomeDetector(taker_fee=0.0)
        opps = detector.detect(markets, obs)
        assert len(opps) >= 1
        buy_opps = [o for o in opps if o.legs[0].side == "BUY"]
        assert len(buy_opps) >= 1

    def test_no_arb_when_sum_is_one(self):
        """No arbitrage when prices sum to 1.0."""
        markets, obs = self._make_event_markets([0.50, 0.30, 0.20])
        detector = MultiOutcomeDetector(taker_fee=0.0)
        opps = detector.detect(markets, obs)
        # Sum of asks = 1.0 → no buy arb
        buy_opps = [o for o in opps if o.legs[0].side == "BUY"]
        assert len(buy_opps) == 0

    def test_sell_all_arb(self):
        """When bid prices sum to more than 1, sell all."""
        markets = []
        orderbooks = {}
        bid_prices = [0.40, 0.40, 0.40]  # sum = 1.20 > 1.0
        for i, bid_price in enumerate(bid_prices):
            mkt = Market(
                condition_id=f"sell_{i}",
                question=f"Outcome {i}?",
                slug=f"sell_{i}",
                tokens=[
                    make_token(f"sell_{i}_yes", "Yes", bid_price),
                    make_token(f"sell_{i}_no", "No", 1 - bid_price),
                ],
                event_slug="sell-event",
            )
            markets.append(mkt)
            orderbooks[f"sell_{i}_yes"] = make_orderbook(
                f"sell_{i}_yes",
                bids=[(bid_price, 50)],
                asks=[(bid_price + 0.05, 50)],
            )
        detector = MultiOutcomeDetector(taker_fee=0.0)
        opps = detector.detect(markets, orderbooks)
        sell_opps = [o for o in opps if o.legs[0].side == "SELL"]
        assert len(sell_opps) >= 1

    def test_single_market_no_detection(self):
        """A single market can't produce multi-outcome arb."""
        markets, obs = self._make_event_markets([0.10])
        detector = MultiOutcomeDetector()
        opps = detector.detect(markets, obs)
        assert opps == []


# ===========================================================================
# Cross-market tests
# ===========================================================================

class TestCrossMarketDetector:

    def test_implication_violation(self):
        """A implies B but bid(A) > ask(B) → arbitrage."""
        detector = CrossMarketDetector(taker_fee=0.0)

        a = make_binary_market("a", "Will X win primary?")
        b = make_binary_market("b", "Will X win general?")

        orderbooks = {
            # A YES is bid at 0.70 (high)
            "a_yes": make_orderbook("a_yes", [(0.70, 100)], [(0.72, 100)]),
            # B YES is offered at 0.60 (low) — violation since A→B means P(A)<=P(B)
            "b_yes": make_orderbook("b_yes", [(0.58, 100)], [(0.60, 100)]),
        }

        pair = MarketPair(a, b, Relationship.IMPLIES)
        opps = detector.detect([pair], orderbooks)
        assert len(opps) == 1
        assert opps[0].expected_profit_pct > 0

    def test_implication_no_violation(self):
        """A implies B and prices are consistent → no arb."""
        detector = CrossMarketDetector(taker_fee=0.0)

        a = make_binary_market("a", "Primary?")
        b = make_binary_market("b", "General?")

        orderbooks = {
            "a_yes": make_orderbook("a_yes", [(0.50, 100)], [(0.52, 100)]),
            "b_yes": make_orderbook("b_yes", [(0.58, 100)], [(0.60, 100)]),
        }
        # bid(A)=0.50 <= ask(B)=0.60 → consistent
        pair = MarketPair(a, b, Relationship.IMPLIES)
        opps = detector.detect([pair], orderbooks)
        assert len(opps) == 0

    def test_mutex_violation(self):
        """Mutually exclusive but bids sum > 1 → sell both."""
        detector = CrossMarketDetector(taker_fee=0.0)

        a = make_binary_market("a", "Team A wins?")
        b = make_binary_market("b", "Team B wins?")

        orderbooks = {
            "a_yes": make_orderbook("a_yes", [(0.60, 80)], [(0.62, 80)]),
            "b_yes": make_orderbook("b_yes", [(0.55, 90)], [(0.57, 90)]),
        }
        # bids: 0.60 + 0.55 = 1.15 > 1.0
        pair = MarketPair(a, b, Relationship.MUTUALLY_EXCLUSIVE)
        opps = detector.detect([pair], orderbooks)
        assert len(opps) == 1
        assert opps[0].expected_profit_usd > 0

    def test_complement_buy_arb(self):
        """Complement markets with asks summing to less than 1."""
        detector = CrossMarketDetector(taker_fee=0.0)

        a = make_binary_market("a", "Before July?")
        b = make_binary_market("b", "After July?")

        orderbooks = {
            "a_yes": make_orderbook("a_yes", [(0.38, 100)], [(0.40, 100)]),
            "b_yes": make_orderbook("b_yes", [(0.48, 100)], [(0.50, 100)]),
        }
        # asks: 0.40 + 0.50 = 0.90 < 1.0
        pair = MarketPair(a, b, Relationship.COMPLEMENT)
        opps = detector.detect([pair], orderbooks)
        buy_opps = [o for o in opps if o.legs[0].side == "BUY"]
        assert len(buy_opps) == 1


# ===========================================================================
# Top-level detector tests
# ===========================================================================

class TestArbitrageDetector:

    def test_scan_all_finds_intra_market_arb(self):
        """The top-level scanner picks up intra-market arbs."""
        detector = ArbitrageDetector(taker_fee=0.0, min_profit_pct=0, min_profit_usd=0)
        market = make_binary_market()

        orderbooks = {
            "cond1_yes": make_orderbook("cond1_yes", [(0.44, 100)], [(0.45, 100)]),
            "cond1_no": make_orderbook("cond1_no", [(0.44, 100)], [(0.46, 100)]),
        }

        opps = detector.scan_all([market], orderbooks)
        assert len(opps) >= 1

    def test_filtering_removes_small_profits(self):
        """Opportunities below the USD threshold are filtered out."""
        detector = ArbitrageDetector(taker_fee=0.0, min_profit_usd=100.0)
        market = make_binary_market()

        orderbooks = {
            "cond1_yes": make_orderbook("cond1_yes", [(0.44, 1)], [(0.45, 1)]),
            "cond1_no": make_orderbook("cond1_no", [(0.44, 1)], [(0.46, 1)]),
        }
        # Profit would be 0.09 * 1 share = $0.09 — below $100 threshold
        opps = detector.scan_all([market], orderbooks)
        assert len(opps) == 0

    def test_results_sorted_by_profit(self):
        """Opportunities are sorted by expected USD profit descending."""
        detector = ArbitrageDetector(taker_fee=0.0, min_profit_pct=0, min_profit_usd=0)

        m1 = make_binary_market("m1", "Market 1")
        m2 = make_binary_market("m2", "Market 2")

        orderbooks = {
            # m1: small arb (0.48+0.48=0.96, profit=0.04)
            "m1_yes": make_orderbook("m1_yes", [(0.47, 10)], [(0.48, 10)]),
            "m1_no": make_orderbook("m1_no", [(0.47, 10)], [(0.48, 10)]),
            # m2: larger arb (0.40+0.40=0.80, profit=0.20) and more shares
            "m2_yes": make_orderbook("m2_yes", [(0.39, 100)], [(0.40, 100)]),
            "m2_no": make_orderbook("m2_no", [(0.39, 100)], [(0.40, 100)]),
        }

        opps = detector.scan_all([m1, m2], orderbooks)
        assert len(opps) >= 2
        # m2 should be first (higher profit)
        assert opps[0].expected_profit_usd >= opps[1].expected_profit_usd


# ===========================================================================
# Model tests
# ===========================================================================

class TestOrderBook:

    def test_best_bid_ask(self):
        ob = make_orderbook("t", [(0.50, 10), (0.49, 20)], [(0.52, 10), (0.53, 20)])
        assert ob.best_bid == 0.50
        assert ob.best_ask == 0.52
        assert ob.mid_price == 0.51
        assert abs(ob.spread - 0.02) < 1e-9

    def test_empty_book(self):
        ob = OrderBook(token_id="t")
        assert ob.best_bid == 0.0
        assert ob.best_ask == 1.0
        assert ob.mid_price == 0.0

    def test_liquidity_at_price(self):
        ob = make_orderbook(
            "t",
            bids=[(0.50, 10), (0.49, 20), (0.48, 30)],
            asks=[(0.52, 10), (0.53, 20), (0.54, 30)],
        )
        from src.models import Side
        # Buying at up to 0.53 should get 10 + 20 = 30 shares
        assert ob.available_liquidity_at_price(Side.BUY, 0.53) == 30
        # Selling at 0.49 or better should get 10 + 20 = 30 shares
        assert ob.available_liquidity_at_price(Side.SELL, 0.49) == 30


class TestMarket:

    def test_is_binary(self):
        m = make_binary_market()
        assert m.is_binary is True

    def test_implied_probability_sum(self):
        m = make_binary_market(yes_price=0.60, no_price=0.40)
        assert abs(m.implied_probability_sum - 1.0) < 1e-9
