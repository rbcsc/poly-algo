#!/usr/bin/env python3
"""Interactive setup script for Polymarket arbitrage bot API access.

Handles wallet generation, .env configuration, dependency installation,
and API connectivity verification. Run with: python setup.py
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import textwrap

ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
REQUIREMENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "requirements.txt")


def _banner(text: str) -> None:
    width = 60
    print()
    print("=" * width)
    print(f"  {text}")
    print("=" * width)


def _step(n: int, text: str) -> None:
    print(f"\n--- Step {n}: {text} ---\n")


def _yes_no(prompt: str, default: bool = True) -> bool:
    suffix = " [Y/n] " if default else " [y/N] "
    answer = input(prompt + suffix).strip().lower()
    if not answer:
        return default
    return answer in ("y", "yes")


# ------------------------------------------------------------------
# Step 1: Install Python dependencies
# ------------------------------------------------------------------

def install_dependencies() -> bool:
    _step(1, "Install Python dependencies")

    if not os.path.exists(REQUIREMENTS):
        print("WARNING: requirements.txt not found. Skipping dependency install.")
        return True

    print("This will install the packages listed in requirements.txt:")
    print("  py-clob-client, requests, websockets, python-dotenv, pydantic, numpy, pytest\n")

    if not _yes_no("Install dependencies now?"):
        print("Skipped. You can install later with: pip install -r requirements.txt")
        return True

    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", REQUIREMENTS, "-q"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"ERROR installing dependencies:\n{result.stderr}")
        return False
    print("Dependencies installed successfully.")
    return True


# ------------------------------------------------------------------
# Step 2: Wallet setup
# ------------------------------------------------------------------

def setup_wallet() -> str | None:
    _step(2, "Polygon wallet setup")

    print(textwrap.dedent("""\
        Polymarket runs on Polygon. To scan markets you don't need a wallet,
        but to execute trades you need a Polygon private key with USDC funds.

        Options:
          1) Generate a new wallet (recommended for fresh start)
          2) Enter an existing private key
          3) Skip for now (dry-run / scan-only mode)
    """))

    choice = input("Choose [1/2/3]: ").strip()

    if choice == "1":
        return _generate_wallet()
    elif choice == "2":
        return _import_wallet()
    else:
        print("\nSkipping wallet setup. The bot will run in scan-only / dry-run mode.")
        print("You can add a PRIVATE_KEY to .env later to enable trading.")
        return ""


def _generate_wallet() -> str | None:
    try:
        from eth_account import Account
    except ImportError:
        print("Installing eth-account for wallet generation...")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "eth-account", "-q"],
            capture_output=True,
        )
        try:
            from eth_account import Account
        except ImportError:
            print("ERROR: Could not install eth-account. Please install it manually:")
            print("  pip install eth-account")
            return None

    acct = Account.create()
    private_key = acct.key.hex()
    if not private_key.startswith("0x"):
        private_key = "0x" + private_key
    address = acct.address

    print(f"\n  New wallet generated!")
    print(f"  Address:     {address}")
    print(f"  Private key: {private_key[:10]}...{private_key[-6:]}")
    print()
    print("  IMPORTANT: Save this private key somewhere secure!")
    print("  It will be written to .env (which is gitignored).")
    print()
    print(f"  To trade, you need to fund this wallet with USDC on Polygon.")
    print(f"  Steps:")
    print(f"    1. Send MATIC to {address} for gas (a few cents is enough)")
    print(f"    2. Send USDC (Polygon) to {address} for trading capital")
    print(f"    3. Approve your wallet on Polymarket (polymarket.com)")
    print()

    if not _yes_no("Continue with this wallet?"):
        return _import_wallet()
    return private_key


def _import_wallet() -> str | None:
    print("\nPaste your Polygon private key (hex format, starts with 0x):")
    print("(Input is NOT hidden in this terminal — be aware of your surroundings)\n")
    key = input("Private key: ").strip()

    if not key:
        print("No key entered. Skipping wallet setup.")
        return ""

    # Basic validation
    if not key.startswith("0x"):
        key = "0x" + key
    hex_part = key[2:]
    if len(hex_part) != 64 or not all(c in "0123456789abcdefABCDEF" for c in hex_part):
        print("WARNING: That doesn't look like a valid 32-byte hex private key.")
        if not _yes_no("Use it anyway?", default=False):
            return ""

    # Try to derive the address
    try:
        from eth_account import Account
        acct = Account.from_key(key)
        print(f"\n  Wallet address: {acct.address}")
    except Exception:
        print("  (Could not derive address — eth-account not installed, but key saved)")

    return key


# ------------------------------------------------------------------
# Step 3: Trading configuration
# ------------------------------------------------------------------

def configure_trading() -> dict:
    _step(3, "Trading configuration")

    config = {
        "MIN_PROFIT_THRESHOLD": "0.50",
        "MAX_POSITION_SIZE": "100.00",
        "LIVE_TRADING": "false",
        "SCAN_INTERVAL": "10",
        "SLIPPAGE_TOLERANCE": "0.02",
    }

    print("Default trading settings:")
    print(f"  Min profit threshold:  ${config['MIN_PROFIT_THRESHOLD']} per trade")
    print(f"  Max position size:     ${config['MAX_POSITION_SIZE']} per trade")
    print(f"  Scan interval:         {config['SCAN_INTERVAL']}s between scans")
    print(f"  Slippage tolerance:    {float(config['SLIPPAGE_TOLERANCE'])*100}%")
    print(f"  Live trading:          OFF (dry-run mode)")
    print()

    if _yes_no("Use these defaults?"):
        return config

    print("\nEnter new values (press Enter to keep the default):\n")

    val = input(f"  Min profit threshold USD [{config['MIN_PROFIT_THRESHOLD']}]: ").strip()
    if val:
        config["MIN_PROFIT_THRESHOLD"] = val

    val = input(f"  Max position size USD [{config['MAX_POSITION_SIZE']}]: ").strip()
    if val:
        config["MAX_POSITION_SIZE"] = val

    val = input(f"  Scan interval seconds [{config['SCAN_INTERVAL']}]: ").strip()
    if val:
        config["SCAN_INTERVAL"] = val

    val = input(f"  Slippage tolerance (0.01=1%) [{config['SLIPPAGE_TOLERANCE']}]: ").strip()
    if val:
        config["SLIPPAGE_TOLERANCE"] = val

    print("\n  Live trading is OFF by default for safety.")
    print("  You can enable it later by setting LIVE_TRADING=true in .env")

    return config


# ------------------------------------------------------------------
# Step 4: Write .env
# ------------------------------------------------------------------

def write_env(private_key: str, trading_config: dict) -> None:
    _step(4, "Write .env file")

    if os.path.exists(ENV_FILE):
        print(f"  Found existing .env at {ENV_FILE}")
        if not _yes_no("Overwrite it?"):
            print("  Keeping existing .env. You can edit it manually.")
            return

    content = textwrap.dedent(f"""\
        # Polymarket Arbitrage Bot Configuration
        # Generated by setup.py

        # Polygon wallet private key
        PRIVATE_KEY={private_key}

        # Chain ID (137 = Polygon mainnet)
        CHAIN_ID=137

        # Signature type: 0=EOA, 1=Magic/email wallet, 2=Browser proxy
        SIGNATURE_TYPE=0

        # API endpoints (defaults work for most users)
        CLOB_API_URL=https://clob.polymarket.com
        GAMMA_API_URL=https://gamma-api.polymarket.com

        # Trading Configuration
        MIN_PROFIT_THRESHOLD={trading_config['MIN_PROFIT_THRESHOLD']}
        MAX_POSITION_SIZE={trading_config['MAX_POSITION_SIZE']}
        LIVE_TRADING={trading_config['LIVE_TRADING']}
        SCAN_INTERVAL={trading_config['SCAN_INTERVAL']}
        SLIPPAGE_TOLERANCE={trading_config['SLIPPAGE_TOLERANCE']}
    """)

    with open(ENV_FILE, "w") as f:
        f.write(content)

    print(f"  .env written to {ENV_FILE}")


# ------------------------------------------------------------------
# Step 5: Verify API connectivity
# ------------------------------------------------------------------

def verify_connection() -> None:
    _step(5, "Verify API connectivity")

    print("Testing connection to Polymarket APIs...\n")

    # Test Gamma API
    try:
        import requests
        resp = requests.get(
            "https://gamma-api.polymarket.com/markets",
            params={"active": "true", "limit": 3, "order": "liquidityNum", "ascending": "false"},
            timeout=10,
        )
        resp.raise_for_status()
        markets = resp.json()
        print(f"  Gamma API:  OK  ({len(markets)} markets returned)")
        if markets:
            for m in markets[:3]:
                q = m.get("question", "?")[:55]
                liq = float(m.get("liquidityNum", 0) or 0)
                print(f"    - {q}...  (liquidity: ${liq:,.0f})")
    except Exception as exc:
        print(f"  Gamma API:  FAILED  ({exc})")

    print()

    # Test CLOB API
    try:
        import requests
        resp = requests.get(
            "https://clob.polymarket.com/sampling-markets",
            params={"next_cursor": "LQ=="},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        count = len(data.get("data", []))
        print(f"  CLOB API:   OK  ({count} sampling markets returned)")
    except Exception as exc:
        print(f"  CLOB API:   FAILED  ({exc})")

    # Test authenticated client if key is present
    from dotenv import load_dotenv
    load_dotenv(ENV_FILE, override=True)
    pk = os.getenv("PRIVATE_KEY", "")
    if pk and pk != "0x_your_private_key_here" and len(pk) >= 66:
        print()
        try:
            from py_clob_client.client import ClobClient
            client = ClobClient(
                "https://clob.polymarket.com",
                key=pk,
                chain_id=137,
            )
            # Derive API creds to verify key works
            client.set_api_creds(client.create_or_derive_api_creds())
            print("  Auth client: OK  (wallet authenticated with CLOB)")
        except Exception as exc:
            print(f"  Auth client: FAILED  ({exc})")
            print("  (Trading will be unavailable, but scanning still works)")
    else:
        print("\n  Auth client: SKIPPED  (no private key configured)")


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

def main() -> None:
    _banner("Polymarket Arbitrage Bot - Setup")

    print(textwrap.dedent("""\
        This script will:
          1. Install Python dependencies
          2. Set up a Polygon wallet (or use your existing one)
          3. Configure trading parameters
          4. Create your .env file
          5. Verify API connectivity

        No API key registration is needed - Polymarket's APIs are public.
        A wallet is only required for executing trades (not for scanning).
    """))

    if not _yes_no("Ready to begin?"):
        print("Setup cancelled.")
        return

    # Step 1
    install_dependencies()

    # Step 2
    private_key = setup_wallet()
    if private_key is None:
        private_key = ""

    # Step 3
    trading_config = configure_trading()

    # Step 4
    write_env(private_key, trading_config)

    # Step 5
    verify_connection()

    # Done
    _banner("Setup Complete!")
    print(textwrap.dedent("""\
        What to do next:

          Scan for opportunities (dry-run, no wallet needed):
            python main.py

          Run the simulator:
            python dry_run.py

          Run tests:
            python -m pytest tests/ -v

          Enable live trading (after funding your wallet):
            Edit .env and set LIVE_TRADING=true

        Configuration is stored in .env (gitignored, never committed).
    """))


if __name__ == "__main__":
    main()
