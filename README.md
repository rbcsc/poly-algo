# Polymarket Arbitrage Scanner

An algorithm that detects and executes arbitrage opportunities on [Polymarket](https://polymarket.com), a prediction market platform built on Polygon.

## Arbitrage Strategies

### 1. Intra-Market (Binary YES/NO Mispricing)

In a binary market, YES + NO tokens form a complete set worth exactly $1. When the sum of the best ask prices for both tokens is less than $1, buying both guarantees a risk-free profit.

- **Buy both**: `ask(YES) + ask(NO) < 1.0` → buy both for guaranteed $1 payout
- **Sell both**: `bid(YES) + bid(NO) > 1.0` → sell/mint pair for profit above $1

### 2. Multi-Outcome (Event-Level Mispricing)

When an event has multiple mutually exclusive outcomes (e.g., "Who will win?"), the YES prices across all outcomes should sum to ~1.0. Deviations create arbitrage:

- **Buy all**: `sum(asks) < 1.0` → buy every YES token; exactly one pays $1
- **Sell all**: `sum(bids) > 1.0` → sell every YES token; max liability is $1

### 3. Cross-Market (Related Market Mispricing)

Logically related markets can be mispriced relative to each other:

- **Implication**: If "X wins primary" implies "X wins general", then P(primary) ≤ P(general)
- **Mutual exclusivity**: If A and B can't both happen, P(A) + P(B) ≤ 1
- **Complements**: If A and B are exhaustive opposites, P(A) + P(B) = 1

## Project Structure

```
poly-algo/
├── main.py                      # Entry point
├── config/
│   └── settings.py              # Environment-based configuration
├── src/
│   ├── client.py                # Polymarket API client (CLOB + Gamma)
│   ├── scanner.py               # Main scanning loop / orchestrator
│   ├── models.py                # Data models
│   ├── arbitrage/
│   │   ├── detector.py          # Top-level detector coordinator
│   │   ├── intra_market.py      # Binary YES/NO mispricing
│   │   ├── multi_outcome.py     # Multi-outcome event mispricing
│   │   └── cross_market.py      # Related market mispricing
│   └── execution/
│       └── executor.py          # Trade execution with risk controls
└── tests/
    └── test_arbitrage.py        # Unit tests (22 tests)
```

## Setup

```bash
# Install dependencies
pip install -r requirements.txt

# Configure credentials
cp .env.example .env
# Edit .env with your private key and trading parameters
```

## Usage

```bash
# Dry-run mode (default) — scans and logs opportunities without trading
python main.py

# Single scan
python main.py --once

# Run N scans
python main.py --scans 5
```

To enable live trading, set `LIVE_TRADING=true` in your `.env` file.

## Configuration

All settings are controlled via environment variables (`.env` file):

| Variable | Default | Description |
|---|---|---|
| `PRIVATE_KEY` | — | Polygon wallet private key |
| `CHAIN_ID` | `137` | Polygon mainnet |
| `LIVE_TRADING` | `false` | Enable real order execution |
| `MIN_PROFIT_THRESHOLD` | `0.50` | Minimum USD profit to execute |
| `MAX_POSITION_SIZE` | `100.00` | Maximum USD per trade |
| `SCAN_INTERVAL` | `10` | Seconds between scans |
| `SLIPPAGE_TOLERANCE` | `0.02` | Max acceptable price movement (2%) |

## Risk Controls

- **Dry-run mode** by default — no real trades without explicit opt-in
- **Slippage checks** before every execution: re-verifies prices haven't moved
- **Position size limits** to cap exposure per trade
- **Minimum profit threshold** to avoid chasing negligible edges
- **Sequential leg execution** with partial-fill logging for manual review
- **Fee awareness** — configurable taker fee deducted from profit calculations

## Tests

```bash
python -m pytest tests/ -v
```
