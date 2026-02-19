#!/usr/bin/env python3
"""12-hour dry-run simulation.

Runs the arbitrage detection engine against simulated market data,
logging every detected opportunity and producing summary statistics.

Usage:
    python dry_run.py                  # Default: 12 hours
    python dry_run.py --hours 1        # 1 hour test
    python dry_run.py --hours 0.1      # ~6 minute quick test
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(__file__))

from src.arbitrage.detector import ArbitrageDetector
from src.simulator import MarketSimulator, SimulatorConfig
from src.models import ArbitrageType

LOG_FILE = os.path.join(os.path.dirname(__file__), "dry_run.log")
RESULTS_FILE = os.path.join(os.path.dirname(__file__), "dry_run_results.json")


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("dry_run")
    logger.setLevel(logging.INFO)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    # File handler
    fh = logging.FileHandler(LOG_FILE, mode="w")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    # Stdout handler
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    return logger


def main() -> None:
    parser = argparse.ArgumentParser(description="Arbitrage dry-run simulation")
    parser.add_argument("--hours", type=float, default=12.0, help="Duration in hours")
    parser.add_argument("--tick-interval", type=float, default=10.0,
                        help="Seconds between ticks (simulated scan interval)")
    parser.add_argument("--seed", type=int, default=42, help="RNG seed for reproducibility")
    args = parser.parse_args()

    logger = setup_logging()

    duration_secs = args.hours * 3600
    total_ticks = int(duration_secs / args.tick_interval)

    logger.info("=" * 70)
    logger.info("POLYMARKET ARBITRAGE DRY-RUN SIMULATION")
    logger.info("=" * 70)
    logger.info("Duration:       %.1f hours (%d ticks @ %.0fs interval)",
                args.hours, total_ticks, args.tick_interval)
    logger.info("RNG seed:       %d", args.seed)
    logger.info("Log file:       %s", LOG_FILE)
    logger.info("Results file:   %s", RESULTS_FILE)
    logger.info("=" * 70)

    # Initialise
    sim_config = SimulatorConfig(
        num_binary_markets=30,
        num_multi_outcome_events=5,
        outcomes_per_event=4,
        arb_injection_rate=0.03,
        arb_magnitude_min=0.005,
        arb_magnitude_max=0.06,
    )
    sim = MarketSimulator(config=sim_config, seed=args.seed)
    detector = ArbitrageDetector(taker_fee=0.0, min_profit_pct=0.001, min_profit_usd=0.01)

    # Stats tracking
    stats = {
        "start_time": datetime.utcnow().isoformat(),
        "total_ticks": total_ticks,
        "tick_interval_s": args.tick_interval,
        "total_opportunities": 0,
        "by_type": {
            ArbitrageType.INTRA_MARKET.value: {"count": 0, "total_profit_usd": 0.0, "max_profit_usd": 0.0},
            ArbitrageType.MULTI_OUTCOME.value: {"count": 0, "total_profit_usd": 0.0, "max_profit_usd": 0.0},
            ArbitrageType.CROSS_MARKET.value: {"count": 0, "total_profit_usd": 0.0, "max_profit_usd": 0.0},
        },
        "profit_timeline": [],     # (tick, cumulative_profit)
        "opportunities_log": [],   # Detailed log of each opportunity
        "ticks_with_arb": 0,
        "consecutive_dry_max": 0,
    }

    cumulative_profit = 0.0
    consecutive_dry = 0
    start_wall = time.time()

    for tick in range(1, total_ticks + 1):
        # Generate new market state
        orderbooks = sim.advance()

        # Run detection
        opps = detector.scan_all(
            markets=sim.all_markets,
            orderbooks=orderbooks,
            event_groups=sim.event_groups,
        )

        if opps:
            stats["ticks_with_arb"] += 1
            consecutive_dry = 0

            for opp in opps:
                stats["total_opportunities"] += 1
                t = opp.arb_type.value
                stats["by_type"][t]["count"] += 1
                stats["by_type"][t]["total_profit_usd"] += opp.expected_profit_usd
                if opp.expected_profit_usd > stats["by_type"][t]["max_profit_usd"]:
                    stats["by_type"][t]["max_profit_usd"] = opp.expected_profit_usd
                cumulative_profit += opp.expected_profit_usd

                stats["opportunities_log"].append({
                    "tick": tick,
                    "type": t,
                    "profit_usd": round(opp.expected_profit_usd, 4),
                    "profit_pct": round(opp.expected_profit_pct * 100, 2),
                    "position_size": round(opp.suggested_position_size, 2),
                    "legs": len(opp.legs),
                    "confidence": opp.confidence,
                    "description": opp.description[:200],
                })

                logger.info(
                    "TICK %d | %s | profit=$%.4f (%.2f%%) | size=$%.2f | %s",
                    tick, t, opp.expected_profit_usd,
                    opp.expected_profit_pct * 100,
                    opp.suggested_position_size,
                    opp.description[:100],
                )
        else:
            consecutive_dry += 1
            if consecutive_dry > stats["consecutive_dry_max"]:
                stats["consecutive_dry_max"] = consecutive_dry

        # Record timeline every 100 ticks
        if tick % 100 == 0:
            stats["profit_timeline"].append({
                "tick": tick,
                "cumulative_profit_usd": round(cumulative_profit, 2),
                "opportunities_so_far": stats["total_opportunities"],
            })

        # Progress log every 500 ticks
        if tick % 500 == 0 or tick == total_ticks:
            elapsed = time.time() - start_wall
            pct = tick / total_ticks * 100
            logger.info(
                "--- Progress: %d/%d ticks (%.1f%%) | "
                "Opportunities: %d | Cumulative profit: $%.2f | "
                "Wall time: %.0fs ---",
                tick, total_ticks, pct,
                stats["total_opportunities"],
                cumulative_profit,
                elapsed,
            )

    # Finalise stats
    stats["end_time"] = datetime.utcnow().isoformat()
    stats["wall_time_seconds"] = round(time.time() - start_wall, 1)
    stats["cumulative_profit_usd"] = round(cumulative_profit, 2)
    stats["arb_frequency_pct"] = round(stats["ticks_with_arb"] / total_ticks * 100, 2)

    # Write results
    with open(RESULTS_FILE, "w") as f:
        json.dump(stats, f, indent=2)

    # Print summary
    logger.info("")
    logger.info("=" * 70)
    logger.info("SIMULATION COMPLETE")
    logger.info("=" * 70)
    logger.info("Duration:                %.1f hours (%d ticks)", args.hours, total_ticks)
    logger.info("Wall clock time:         %.1fs", stats["wall_time_seconds"])
    logger.info("Total opportunities:     %d", stats["total_opportunities"])
    logger.info("Ticks with arb:          %d / %d (%.1f%%)",
                stats["ticks_with_arb"], total_ticks, stats["arb_frequency_pct"])
    logger.info("Max consecutive dry:     %d ticks", stats["consecutive_dry_max"])
    logger.info("Cumulative profit:       $%.2f", cumulative_profit)
    logger.info("")
    for t, s in stats["by_type"].items():
        if s["count"] > 0:
            logger.info("  %-15s  count=%-5d  total=$%-10.2f  max=$%.2f",
                        t, s["count"], s["total_profit_usd"], s["max_profit_usd"])
    logger.info("")
    logger.info("Detailed results: %s", RESULTS_FILE)
    logger.info("Full log:         %s", LOG_FILE)
    logger.info("=" * 70)


if __name__ == "__main__":
    main()
