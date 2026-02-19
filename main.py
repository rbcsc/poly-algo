#!/usr/bin/env python3
"""Polymarket Arbitrage Scanner — entry point.

Usage:
    # Dry-run mode (default): scans and logs opportunities without trading
    python main.py

    # Live mode: set LIVE_TRADING=true in .env
    python main.py

    # Single scan (no loop)
    python main.py --once

    # Custom scan count
    python main.py --scans 5
"""

import argparse
import logging
import sys

from config.settings import load_config
from src.scanner import MarketScanner


def setup_logging() -> None:
    """Configure structured logging to stdout."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    # Quiet noisy libraries
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("requests").setLevel(logging.WARNING)


def main() -> None:
    parser = argparse.ArgumentParser(description="Polymarket Arbitrage Scanner")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single scan and exit",
    )
    parser.add_argument(
        "--scans",
        type=int,
        default=0,
        help="Number of scans to run (0 = infinite loop)",
    )
    args = parser.parse_args()

    setup_logging()
    config = load_config()

    scanner = MarketScanner(config)

    max_scans = 1 if args.once else args.scans
    scanner.run(max_scans=max_scans)


if __name__ == "__main__":
    main()
