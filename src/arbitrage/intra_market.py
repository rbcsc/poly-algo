"""Intra-market arbitrage detection.

In a binary market the YES and NO tokens are complementary: holding one of
each guarantees a $1 payout regardless of outcome.  Therefore:

    best_ask(YES) + best_ask(NO) < $1.00  →  buy both for a risk-free profit
    best_bid(YES) + best_bid(NO) > $1.00  →  sell both (if held) for profit

The first case is the classic "buy the set cheap" arbitrage.  The second
applies only when you already hold both tokens (or can short via lending),
which is rare on Polymarket, so we focus primarily on the ask-side.

Fees are accounted for: Polymarket currently charges 0% maker / ~2% taker
on some sport markets, so we parameterise the fee rate.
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

# Default taker fee on Polymarket (0 for most crypto/politics markets).
DEFAULT_TAKER_FEE = 0.00


@dataclass
class IntraMarketDetector:
    """Detect mispricing between YES and NO tokens in a binary market."""

    taker_fee: float = DEFAULT_TAKER_FEE

    def detect(
        self,
        market: Market,
        orderbooks: dict[str, OrderBook],
    ) -> list[ArbitrageOpportunity]:
        """Return arbitrage opportunities for a single binary market.

        Parameters
        ----------
        market : Market
            A binary market with exactly two tokens.
        orderbooks : dict[str, OrderBook]
            Mapping of token_id -> OrderBook for the market's tokens.
        """
        if not market.is_binary or len(market.tokens) != 2:
            return []

        token_yes, token_no = market.tokens[0], market.tokens[1]
        ob_yes = orderbooks.get(token_yes.token_id)
        ob_no = orderbooks.get(token_no.token_id)

        if not ob_yes or not ob_no:
            return []

        opportunities: list[ArbitrageOpportunity] = []

        # --- Strategy 1: Buy both sides for less than $1 ---
        ask_yes = ob_yes.best_ask
        ask_no = ob_no.best_ask

        if ask_yes > 0 and ask_no > 0:
            total_cost = ask_yes + ask_no
            fee = total_cost * self.taker_fee
            net_cost = total_cost + fee
            # Payout is always $1 when one outcome resolves
            profit_per_share = 1.0 - net_cost

            if profit_per_share > 0:
                # Determine executable size (min liquidity at top-of-book)
                max_shares_yes = ob_yes.asks[0].size if ob_yes.asks else 0
                max_shares_no = ob_no.asks[0].size if ob_no.asks else 0
                executable_shares = min(max_shares_yes, max_shares_no)

                if executable_shares > 0:
                    profit_pct = profit_per_share / net_cost
                    profit_usd = profit_per_share * executable_shares

                    opp = ArbitrageOpportunity(
                        arb_type=ArbitrageType.INTRA_MARKET,
                        markets=[market],
                        description=(
                            f"Buy YES @ {ask_yes:.4f} + NO @ {ask_no:.4f} = "
                            f"{total_cost:.4f} (fee: {fee:.4f}). "
                            f"Guaranteed payout $1. "
                            f"Profit: ${profit_per_share:.4f}/share "
                            f"({profit_pct:.2%})"
                        ),
                        expected_profit_pct=profit_pct,
                        expected_profit_usd=profit_usd,
                        suggested_position_size=net_cost * executable_shares,
                        legs=[
                            TradeLeg(
                                market=market,
                                token=token_yes,
                                side=Side.BUY,
                                price=ask_yes,
                                size=executable_shares,
                                cost=ask_yes * executable_shares,
                            ),
                            TradeLeg(
                                market=market,
                                token=token_no,
                                side=Side.BUY,
                                price=ask_no,
                                size=executable_shares,
                                cost=ask_no * executable_shares,
                            ),
                        ],
                        confidence=0.95,
                        risk_notes=(
                            "Execution risk: both legs must fill simultaneously. "
                            "Price may move between leg executions."
                        ),
                    )
                    opportunities.append(opp)

        # --- Strategy 2: Sell both sides for more than $1 (if holding) ---
        bid_yes = ob_yes.best_bid
        bid_no = ob_no.best_bid

        if bid_yes > 0 and bid_no > 0:
            total_proceeds = bid_yes + bid_no
            fee = total_proceeds * self.taker_fee
            net_proceeds = total_proceeds - fee

            if net_proceeds > 1.0:
                max_shares_yes = ob_yes.bids[0].size if ob_yes.bids else 0
                max_shares_no = ob_no.bids[0].size if ob_no.bids else 0
                executable_shares = min(max_shares_yes, max_shares_no)

                if executable_shares > 0:
                    profit_per_share = net_proceeds - 1.0
                    profit_pct = profit_per_share / 1.0  # Cost basis is $1 per pair
                    profit_usd = profit_per_share * executable_shares

                    opp = ArbitrageOpportunity(
                        arb_type=ArbitrageType.INTRA_MARKET,
                        markets=[market],
                        description=(
                            f"Sell YES @ {bid_yes:.4f} + NO @ {bid_no:.4f} = "
                            f"{total_proceeds:.4f} (fee: {fee:.4f}). "
                            f"Cost to mint pair: $1. "
                            f"Profit: ${profit_per_share:.4f}/share "
                            f"({profit_pct:.2%})"
                        ),
                        expected_profit_pct=profit_pct,
                        expected_profit_usd=profit_usd,
                        suggested_position_size=executable_shares,
                        legs=[
                            TradeLeg(
                                market=market,
                                token=token_yes,
                                side=Side.SELL,
                                price=bid_yes,
                                size=executable_shares,
                                cost=bid_yes * executable_shares,
                            ),
                            TradeLeg(
                                market=market,
                                token=token_no,
                                side=Side.SELL,
                                price=bid_no,
                                size=executable_shares,
                                cost=bid_no * executable_shares,
                            ),
                        ],
                        confidence=0.90,
                        risk_notes=(
                            "Requires minting a YES+NO pair ($1) or already holding both. "
                            "Execution risk on multi-leg trade."
                        ),
                    )
                    opportunities.append(opp)

        return opportunities
