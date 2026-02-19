"""Top-level arbitrage detector that orchestrates all sub-detectors."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from src.arbitrage.cross_market import CrossMarketDetector, MarketPair
from src.arbitrage.intra_market import IntraMarketDetector
from src.arbitrage.multi_outcome import MultiOutcomeDetector
from src.models import ArbitrageOpportunity, Market, OrderBook

logger = logging.getLogger(__name__)


@dataclass
class ArbitrageDetector:
    """Coordinates all arbitrage detection strategies."""

    taker_fee: float = 0.0
    min_profit_pct: float = 0.001   # 0.1% minimum to surface
    min_profit_usd: float = 0.10    # $0.10 minimum

    intra: IntraMarketDetector = field(init=False)
    multi: MultiOutcomeDetector = field(init=False)
    cross: CrossMarketDetector = field(init=False)

    def __post_init__(self) -> None:
        self.intra = IntraMarketDetector(taker_fee=self.taker_fee)
        self.multi = MultiOutcomeDetector(taker_fee=self.taker_fee)
        self.cross = CrossMarketDetector(taker_fee=self.taker_fee)

    def scan_all(
        self,
        markets: list[Market],
        orderbooks: dict[str, OrderBook],
        event_groups: dict[str, list[Market]] | None = None,
        cross_market_pairs: list[MarketPair] | None = None,
    ) -> list[ArbitrageOpportunity]:
        """Run all detectors and return filtered, ranked opportunities.

        Parameters
        ----------
        markets : list[Market]
            All active markets to scan.
        orderbooks : dict[str, OrderBook]
            Order books keyed by token_id.
        event_groups : dict[str, list[Market]] | None
            Markets grouped by event slug for multi-outcome detection.
        cross_market_pairs : list[MarketPair] | None
            Pre-identified logically related market pairs.
        """
        all_opps: list[ArbitrageOpportunity] = []

        # 1. Intra-market (binary YES/NO mispricing)
        for market in markets:
            if market.is_binary:
                opps = self.intra.detect(market, orderbooks)
                all_opps.extend(opps)

        logger.info("Intra-market scan: %d opportunities", len(all_opps))

        # 2. Multi-outcome (event-level mispricing)
        if event_groups:
            multi_count = 0
            for event_slug, event_markets in event_groups.items():
                if len(event_markets) >= 2:
                    opps = self.multi.detect(event_markets, orderbooks)
                    all_opps.extend(opps)
                    multi_count += len(opps)
            logger.info("Multi-outcome scan: %d opportunities", multi_count)

        # 3. Cross-market (logically related markets)
        if cross_market_pairs:
            opps = self.cross.detect(cross_market_pairs, orderbooks)
            all_opps.extend(opps)
            logger.info("Cross-market scan: %d opportunities", len(opps))

        # Also run auto-detection for complement markets
        opps = self.cross.detect_complement_markets(markets, orderbooks)
        all_opps.extend(opps)

        # Filter and rank
        filtered = self._filter(all_opps)
        filtered.sort(key=lambda o: o.expected_profit_usd, reverse=True)

        logger.info(
            "Total: %d raw → %d after filtering",
            len(all_opps),
            len(filtered),
        )
        return filtered

    def _filter(
        self, opps: list[ArbitrageOpportunity]
    ) -> list[ArbitrageOpportunity]:
        """Remove opportunities below profitability thresholds."""
        return [
            o
            for o in opps
            if o.expected_profit_pct >= self.min_profit_pct
            and o.expected_profit_usd >= self.min_profit_usd
            and o.is_actionable
        ]
