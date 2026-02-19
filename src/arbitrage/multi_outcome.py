"""Multi-outcome arbitrage detection.

Some Polymarket events are structured as multiple binary markets that together
represent a mutually exclusive set of outcomes.  For example, "Who will win
the 2028 election?" might have separate YES/NO markets for each candidate.

If only one candidate can win, the YES prices across all candidates should
sum to approximately 1.0.  When they don't, there's an arbitrage:

    Sum(YES prices) > 1.0  →  sell (short) every YES; guaranteed net profit
    Sum(YES prices) < 1.0  →  buy every YES; guaranteed one pays out $1

The "buy all" case is straightforward; the "sell all" case requires holding
or minting YES tokens for each outcome.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from src.models import (
    ArbitrageOpportunity,
    ArbitrageType,
    Market,
    OrderBook,
    Side,
    TradeLeg,
)

logger = logging.getLogger(__name__)


@dataclass
class MultiOutcomeDetector:
    """Detect arbitrage across mutually exclusive outcome markets within an event."""

    taker_fee: float = 0.0

    def detect(
        self,
        event_markets: list[Market],
        orderbooks: dict[str, OrderBook],
    ) -> list[ArbitrageOpportunity]:
        """Scan a group of related markets for multi-outcome arbitrage.

        Parameters
        ----------
        event_markets : list[Market]
            Markets belonging to the same event, each representing one
            possible outcome (binary YES/NO market per outcome).
        orderbooks : dict[str, OrderBook]
            Mapping of token_id -> OrderBook.
        """
        if len(event_markets) < 2:
            return []

        opportunities: list[ArbitrageOpportunity] = []

        # Collect the YES token from each market (first token by convention)
        yes_tokens_and_books: list[tuple[Market, OrderBook]] = []
        for mkt in event_markets:
            if not mkt.tokens:
                continue
            yes_token = mkt.tokens[0]
            ob = orderbooks.get(yes_token.token_id)
            if ob:
                yes_tokens_and_books.append((mkt, ob))

        if len(yes_tokens_and_books) < 2:
            return []

        # --- Strategy 1: Buy all YES tokens (asks sum < 1.0) ---
        total_ask = 0.0
        min_executable = float("inf")
        all_have_asks = True

        for mkt, ob in yes_tokens_and_books:
            if not ob.asks:
                all_have_asks = False
                break
            total_ask += ob.best_ask
            min_executable = min(min_executable, ob.asks[0].size)

        if all_have_asks and min_executable > 0:
            fee = total_ask * self.taker_fee
            net_cost = total_ask + fee
            # Exactly one YES token will pay out $1
            profit_per_set = 1.0 - net_cost

            if profit_per_set > 0:
                profit_pct = profit_per_set / net_cost
                profit_usd = profit_per_set * min_executable

                legs = []
                for mkt, ob in yes_tokens_and_books:
                    yes_token = mkt.tokens[0]
                    legs.append(
                        TradeLeg(
                            market=mkt,
                            token=yes_token,
                            side=Side.BUY,
                            price=ob.best_ask,
                            size=min_executable,
                            cost=ob.best_ask * min_executable,
                        )
                    )

                event_desc = event_markets[0].event_slug or "unknown event"
                opp = ArbitrageOpportunity(
                    arb_type=ArbitrageType.MULTI_OUTCOME,
                    markets=event_markets,
                    description=(
                        f"Buy YES on all {len(yes_tokens_and_books)} outcomes "
                        f"in '{event_desc}'. "
                        f"Total ask cost: {total_ask:.4f} + fee {fee:.4f} = "
                        f"{net_cost:.4f}. Payout: $1. "
                        f"Profit: ${profit_per_set:.4f}/set ({profit_pct:.2%})"
                    ),
                    expected_profit_pct=profit_pct,
                    expected_profit_usd=profit_usd,
                    suggested_position_size=net_cost * min_executable,
                    legs=legs,
                    confidence=0.85,
                    risk_notes=(
                        f"Multi-leg trade ({len(legs)} legs). "
                        "All legs must execute. Markets must be truly mutually exclusive. "
                        "Verify event structure before trading."
                    ),
                )
                opportunities.append(opp)

        # --- Strategy 2: Sell all YES tokens (bids sum > 1.0) ---
        total_bid = 0.0
        min_executable_sell = float("inf")
        all_have_bids = True

        for mkt, ob in yes_tokens_and_books:
            if not ob.bids:
                all_have_bids = False
                break
            total_bid += ob.best_bid
            min_executable_sell = min(min_executable_sell, ob.bids[0].size)

        if all_have_bids and min_executable_sell > 0:
            fee = total_bid * self.taker_fee
            net_proceeds = total_bid - fee
            # Cost: $1 to mint one YES token per outcome (or hold existing)
            # One YES will resolve to $1 (loss), rest resolve to $0
            # Net cost = $1 (the winning payout)
            profit_per_set = net_proceeds - 1.0

            if profit_per_set > 0:
                profit_pct = profit_per_set / 1.0
                profit_usd = profit_per_set * min_executable_sell

                legs = []
                for mkt, ob in yes_tokens_and_books:
                    yes_token = mkt.tokens[0]
                    legs.append(
                        TradeLeg(
                            market=mkt,
                            token=yes_token,
                            side=Side.SELL,
                            price=ob.best_bid,
                            size=min_executable_sell,
                            cost=ob.best_bid * min_executable_sell,
                        )
                    )

                event_desc = event_markets[0].event_slug or "unknown event"
                opp = ArbitrageOpportunity(
                    arb_type=ArbitrageType.MULTI_OUTCOME,
                    markets=event_markets,
                    description=(
                        f"Sell YES on all {len(yes_tokens_and_books)} outcomes "
                        f"in '{event_desc}'. "
                        f"Total bid proceeds: {total_bid:.4f} - fee {fee:.4f} = "
                        f"{net_proceeds:.4f}. "
                        f"Liability: $1 (one outcome pays out). "
                        f"Profit: ${profit_per_set:.4f}/set ({profit_pct:.2%})"
                    ),
                    expected_profit_pct=profit_pct,
                    expected_profit_usd=profit_usd,
                    suggested_position_size=min_executable_sell,
                    legs=legs,
                    confidence=0.80,
                    risk_notes=(
                        f"Multi-leg trade ({len(legs)} legs). "
                        "Requires holding or minting YES tokens for every outcome. "
                        "Verify outcomes are truly mutually exclusive and exhaustive."
                    ),
                )
                opportunities.append(opp)

        return opportunities
