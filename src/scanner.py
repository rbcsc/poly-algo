"""Market scanner — the main orchestration loop.

Continuously fetches markets, builds order books, runs arbitrage
detection, and dispatches opportunities to the executor.
"""

from __future__ import annotations

import logging
import time

from config.settings import AppConfig
from src.arbitrage.detector import ArbitrageDetector
from src.client import PolymarketClient
from src.execution.executor import TradeExecutor
from src.models import Market, OrderBook

logger = logging.getLogger(__name__)


class MarketScanner:
    """Scans Polymarket for arbitrage opportunities on a loop."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.client = PolymarketClient(config.polymarket)
        self.detector = ArbitrageDetector(
            min_profit_usd=config.trading.min_profit_threshold,
        )
        self.executor = TradeExecutor(
            client=self.client,
            config=config.trading,
        )
        self._scan_count = 0

    def run(self, max_scans: int = 0) -> None:
        """Start the scanning loop.

        Parameters
        ----------
        max_scans : int
            Stop after this many scans (0 = run forever).
        """
        logger.info("Starting Polymarket arbitrage scanner")
        logger.info(
            "Mode: %s | Min profit: $%.2f | Max position: $%.2f | Interval: %ds",
            "LIVE" if self.config.trading.live_trading else "DRY RUN",
            self.config.trading.min_profit_threshold,
            self.config.trading.max_position_size,
            self.config.trading.scan_interval,
        )

        while True:
            self._scan_count += 1
            logger.info("--- Scan #%d ---", self._scan_count)

            try:
                self._run_single_scan()
            except KeyboardInterrupt:
                logger.info("Scanner stopped by user")
                break
            except Exception as exc:
                logger.error("Scan failed: %s", exc, exc_info=True)

            if max_scans > 0 and self._scan_count >= max_scans:
                logger.info("Reached max scans (%d), stopping", max_scans)
                break

            logger.info(
                "Sleeping %ds before next scan...",
                self.config.trading.scan_interval,
            )
            time.sleep(self.config.trading.scan_interval)

    def _run_single_scan(self) -> None:
        """Execute one full scan cycle."""
        # 1. Fetch active markets
        markets = self.client.get_active_markets(limit=200, min_liquidity=500)
        if not markets:
            logger.warning("No markets fetched, skipping scan")
            return

        # 2. Group markets by event for multi-outcome detection
        event_groups = self._group_by_event(markets)

        # 3. Fetch order books for all tokens
        orderbooks = self._fetch_orderbooks(markets)

        # 4. Run detection
        opportunities = self.detector.scan_all(
            markets=markets,
            orderbooks=orderbooks,
            event_groups=event_groups,
        )

        if not opportunities:
            logger.info("No arbitrage opportunities found")
            return

        logger.info("Found %d opportunities:", len(opportunities))
        for i, opp in enumerate(opportunities):
            logger.info(
                "  %d. [%s] profit=$%.4f (%.2f%%) — %s",
                i + 1,
                opp.arb_type.value,
                opp.expected_profit_usd,
                opp.expected_profit_pct * 100,
                opp.description[:120],
            )

        # 5. Execute the best opportunity
        best = opportunities[0]
        self.executor.execute(best)

    def _group_by_event(self, markets: list[Market]) -> dict[str, list[Market]]:
        """Group markets by their event slug."""
        groups: dict[str, list[Market]] = {}
        for m in markets:
            if m.event_slug:
                groups.setdefault(m.event_slug, []).append(m)
        # Only keep events with multiple markets (potential multi-outcome arb)
        return {k: v for k, v in groups.items() if len(v) >= 2}

    def _fetch_orderbooks(self, markets: list[Market]) -> dict[str, OrderBook]:
        """Fetch order books for every token across all markets."""
        orderbooks: dict[str, OrderBook] = {}
        token_ids = [
            token.token_id for market in markets for token in market.tokens
        ]
        logger.info("Fetching %d order books...", len(token_ids))

        for tid in token_ids:
            ob = self.client.get_orderbook(tid)
            if ob.bids or ob.asks:
                orderbooks[tid] = ob
            # Small delay to respect rate limits (50 req / 10s for /books)
            time.sleep(0.2)

        logger.info("Fetched %d non-empty order books", len(orderbooks))
        return orderbooks
