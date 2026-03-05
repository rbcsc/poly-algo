#!/usr/bin/env python3
"""One-click quickstart: installs dependencies, creates config, and runs the scanner."""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(ROOT, ".env")
ENV_EXAMPLE = os.path.join(ROOT, ".env.example")
REQUIREMENTS = os.path.join(ROOT, "requirements.txt")


def run(description, cmd):
    print(f"\n>> {description}...")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"   FAILED: {result.stderr.strip()}")
        return False
    print(f"   Done.")
    return True


def main():
    print("=" * 50)
    print("  Polymarket Arbitrage Bot - Quick Start")
    print("=" * 50)

    # Step 1: Install dependencies
    if os.path.exists(REQUIREMENTS):
        run("Installing Python dependencies",
            [sys.executable, "-m", "pip", "install", "-r", REQUIREMENTS, "-q"])
    else:
        print("\nWARNING: requirements.txt not found, skipping install.")

    # Step 2: Create .env if it doesn't exist
    if not os.path.exists(ENV_FILE):
        if os.path.exists(ENV_EXAMPLE):
            import shutil
            shutil.copy(ENV_EXAMPLE, ENV_FILE)
            print(f"\n>> Created .env from .env.example")
        else:
            with open(ENV_FILE, "w") as f:
                f.write(
                    "PRIVATE_KEY=\n"
                    "CHAIN_ID=137\n"
                    "SIGNATURE_TYPE=0\n"
                    "CLOB_API_URL=https://clob.polymarket.com\n"
                    "GAMMA_API_URL=https://gamma-api.polymarket.com\n"
                    "MIN_PROFIT_THRESHOLD=0.50\n"
                    "MAX_POSITION_SIZE=100.00\n"
                    "LIVE_TRADING=false\n"
                    "SCAN_INTERVAL=10\n"
                    "SLIPPAGE_TOLERANCE=0.02\n"
                )
            print(f"\n>> Created .env with safe defaults (dry-run mode, no wallet)")
    else:
        print(f"\n>> .env already exists, keeping it.")

    # Step 3: Run the scanner in dry-run mode (single scan)
    print("\n" + "=" * 50)
    print("  Setup complete! Starting a single scan...")
    print("  (Dry-run mode - no real trades)")
    print("=" * 50 + "\n")

    main_py = os.path.join(ROOT, "main.py")
    subprocess.run([sys.executable, main_py, "--once"])


if __name__ == "__main__":
    main()
