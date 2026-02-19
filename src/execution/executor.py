"""Trade execution engine with risk controls.

Handles the actual execution of arbitrage trades, including:
- Position size limits
- Slippage protection
- Dry-run mode for testing
- Sequential leg execution with rollback awareness
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from config.settings import TradingConfig
from src.client import PolymarketClient
from src.models import (
    ArbitrageOpportunity,
    ExecutionResult,
    Side,
    TradeLeg,
)

logger = logging.getLogger(__name__)


@dataclass
class TradeExecutor:
    """Executes arbitrage trades with risk management."""

    client: PolymarketClient
    config: TradingConfig
    # Track cumulative exposure
    _open_exposure: float = field(default=0.0, init=False)
    _executed_trades: list[dict] = field(default_factory=list, init=False)

    def execute(self, opportunity: ArbitrageOpportunity) -> list[ExecutionResult]:
        """Execute all legs of an arbitrage opportunity.

        Returns a list of ExecutionResult, one per leg.
        """
        if not opportunity.is_actionable:
            logger.warning("Opportunity is not actionable, skipping")
            return []

        # --- Pre-trade checks ---
        if not self._pre_trade_checks(opportunity):
            return []

        if not self.config.live_trading:
            return self._dry_run(opportunity)

        # --- Execute legs sequentially ---
        results: list[ExecutionResult] = []
        for i, leg in enumerate(opportunity.legs):
            logger.info("Executing leg %d/%d: %s", i + 1, len(opportunity.legs), leg.description)

            result = self._execute_leg(leg)
            results.append(result)

            if not result.success:
                logger.error(
                    "Leg %d failed: %s. Stopping execution.",
                    i + 1,
                    result.error,
                )
                # Log partial execution for manual review
                self._log_partial_execution(opportunity, results)
                break

            # Brief pause between legs to let the book settle
            if i < len(opportunity.legs) - 1:
                time.sleep(0.1)

        if all(r.success for r in results):
            total_cost = sum(r.filled_price * r.filled_size for r in results)
            self._open_exposure += total_cost
            self._executed_trades.append(
                {
                    "opportunity": opportunity.description,
                    "results": results,
                    "timestamp": time.time(),
                }
            )
            logger.info(
                "All %d legs executed. Estimated profit: $%.4f",
                len(results),
                opportunity.expected_profit_usd,
            )

        return results

    def _pre_trade_checks(self, opportunity: ArbitrageOpportunity) -> bool:
        """Validate the trade against risk parameters before execution."""
        # Check position size limit
        if opportunity.suggested_position_size > self.config.max_position_size:
            logger.warning(
                "Position size $%.2f exceeds max $%.2f",
                opportunity.suggested_position_size,
                self.config.max_position_size,
            )
            return False

        # Check minimum profit threshold
        if opportunity.expected_profit_usd < self.config.min_profit_threshold:
            logger.debug(
                "Profit $%.4f below threshold $%.2f",
                opportunity.expected_profit_usd,
                self.config.min_profit_threshold,
            )
            return False

        # Check slippage: re-verify prices haven't moved beyond tolerance
        for leg in opportunity.legs:
            current_price = self.client.get_price(
                leg.token.token_id,
                "buy" if leg.side == Side.BUY else "sell",
            )
            if current_price <= 0:
                logger.warning("Cannot verify current price for %s", leg.token.token_id)
                return False

            slippage = abs(current_price - leg.price) / leg.price
            if slippage > self.config.slippage_tolerance:
                logger.warning(
                    "Price slippage %.2f%% exceeds tolerance %.2f%% for %s",
                    slippage * 100,
                    self.config.slippage_tolerance * 100,
                    leg.token.token_id,
                )
                return False

        return True

    def _execute_leg(self, leg: TradeLeg) -> ExecutionResult:
        """Execute a single trade leg."""
        try:
            resp = self.client.place_limit_order(
                token_id=leg.token.token_id,
                side=leg.side.value,
                price=leg.price,
                size=leg.size,
            )

            if resp and resp.get("success"):
                return ExecutionResult(
                    success=True,
                    order_id=resp.get("orderID", ""),
                    filled_size=leg.size,
                    filled_price=leg.price,
                )
            else:
                error_msg = resp.get("errorMsg", "Unknown error") if resp else "No response"
                return ExecutionResult(success=False, error=error_msg)

        except Exception as exc:
            return ExecutionResult(success=False, error=str(exc))

    def _dry_run(self, opportunity: ArbitrageOpportunity) -> list[ExecutionResult]:
        """Simulate execution without placing real orders."""
        logger.info("=" * 60)
        logger.info("DRY RUN — Opportunity detected:")
        logger.info("  Type: %s", opportunity.arb_type.value)
        logger.info("  %s", opportunity.description)
        logger.info("  Expected profit: $%.4f (%.2f%%)",
                     opportunity.expected_profit_usd,
                     opportunity.expected_profit_pct * 100)
        logger.info("  Position size: $%.2f", opportunity.suggested_position_size)
        logger.info("  Confidence: %.0f%%", opportunity.confidence * 100)
        logger.info("  Risk: %s", opportunity.risk_notes)
        logger.info("  Legs:")
        for i, leg in enumerate(opportunity.legs):
            logger.info("    %d. %s", i + 1, leg.description)
        logger.info("=" * 60)

        return [
            ExecutionResult(
                success=True,
                order_id=f"DRY_RUN_{i}",
                filled_size=leg.size,
                filled_price=leg.price,
            )
            for i, leg in enumerate(opportunity.legs)
        ]

    def _log_partial_execution(
        self,
        opportunity: ArbitrageOpportunity,
        results: list[ExecutionResult],
    ) -> None:
        """Log details of partially executed trades for manual intervention."""
        logger.error("PARTIAL EXECUTION — Manual review required!")
        logger.error("Opportunity: %s", opportunity.description)
        for i, (leg, result) in enumerate(zip(opportunity.legs, results)):
            status = "FILLED" if result.success else "FAILED"
            logger.error(
                "  Leg %d [%s]: %s (order: %s)",
                i + 1,
                status,
                leg.description,
                result.order_id or result.error,
            )
