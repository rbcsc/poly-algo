#!/usr/bin/env python3
"""Quick connectivity check for Polymarket APIs.

Run anytime to verify your setup is working:
    python verify_connection.py
"""

from __future__ import annotations

import os
import sys
import time


def main() -> int:
    ok = True

    print("\nPolymarket API Connectivity Check")
    print("=" * 45)

    # ------------------------------------------------------------------
    # 1. Check .env exists
    # ------------------------------------------------------------------
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(env_path):
        print(f"\n  .env file:   FOUND")
    else:
        print(f"\n  .env file:   MISSING  (run 'python setup.py' first)")
        ok = False

    # Load env vars
    try:
        from dotenv import load_dotenv
        load_dotenv(env_path, override=True)
    except ImportError:
        print("  python-dotenv not installed. Run: pip install python-dotenv")
        return 1

    # ------------------------------------------------------------------
    # 2. Check dependencies
    # ------------------------------------------------------------------
    print()
    deps = {
        "requests": "requests",
        "pydantic": "pydantic",
        "numpy": "numpy",
        "py_clob_client": "py-clob-client",
    }
    for mod, pkg in deps.items():
        try:
            __import__(mod)
            print(f"  {pkg:20s} installed")
        except ImportError:
            print(f"  {pkg:20s} MISSING  (pip install {pkg})")
            ok = False

    # ------------------------------------------------------------------
    # 3. Test Gamma API
    # ------------------------------------------------------------------
    print()
    import requests

    gamma_url = os.getenv("GAMMA_API_URL", "https://gamma-api.polymarket.com")
    try:
        t0 = time.monotonic()
        resp = requests.get(
            f"{gamma_url}/markets",
            params={"active": "true", "limit": 5, "order": "liquidityNum", "ascending": "false"},
            timeout=10,
        )
        resp.raise_for_status()
        markets = resp.json()
        ms = (time.monotonic() - t0) * 1000
        print(f"  Gamma API:   OK  ({len(markets)} markets, {ms:.0f}ms)")
        for m in markets[:3]:
            q = m.get("question", "?")[:50]
            print(f"    - {q}")
    except Exception as exc:
        print(f"  Gamma API:   FAILED  ({exc})")
        ok = False

    # ------------------------------------------------------------------
    # 4. Test CLOB API
    # ------------------------------------------------------------------
    clob_url = os.getenv("CLOB_API_URL", "https://clob.polymarket.com")
    try:
        t0 = time.monotonic()
        resp = requests.get(
            f"{clob_url}/sampling-markets",
            params={"next_cursor": "LQ=="},
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        ms = (time.monotonic() - t0) * 1000
        count = len(data.get("data", []))
        print(f"  CLOB API:    OK  ({count} sampling markets, {ms:.0f}ms)")
    except Exception as exc:
        print(f"  CLOB API:    FAILED  ({exc})")
        ok = False

    # ------------------------------------------------------------------
    # 5. Check wallet / auth
    # ------------------------------------------------------------------
    pk = os.getenv("PRIVATE_KEY", "")
    if pk and pk != "0x_your_private_key_here" and len(pk) >= 66:
        try:
            from py_clob_client.client import ClobClient
            client = ClobClient(clob_url, key=pk, chain_id=int(os.getenv("CHAIN_ID", "137")))
            client.set_api_creds(client.create_or_derive_api_creds())
            print(f"  Auth client: OK  (wallet authenticated)")
        except Exception as exc:
            print(f"  Auth client: FAILED  ({exc})")
            print(f"               Scanning still works; trading requires a valid key.")
    else:
        print(f"  Auth client: SKIPPED  (no private key in .env)")

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    print()
    if ok:
        print("All checks passed. You're ready to run: python main.py")
    else:
        print("Some checks failed. Fix the issues above, then re-run this script.")
    print()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
