"""Polymarket API client wrapper.

Wraps the CLOB API and Gamma API to provide a unified interface
for market discovery, price fetching, and order management.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

import requests

from config.settings import PolymarketConfig
from src.models import Market, OrderBook, OrderBookLevel, Token

logger = logging.getLogger(__name__)

# Gamma API returns paginated results; fetch up to this many markets per request.
_GAMMA_PAGE_SIZE = 100


class PolymarketClient:
    """Unified client for Polymarket's CLOB and Gamma APIs."""

    def __init__(self, config: PolymarketConfig) -> None:
        self.config = config
        self.clob_url = config.clob_api_url.rstrip("/")
        self.gamma_url = config.gamma_api_url.rstrip("/")
        self._session = requests.Session()
        self._session.headers.update({"Accept": "application/json"})

        # Optional: authenticated CLOB client for trading
        self._clob_client = None
        if config.private_key:
            self._init_clob_client()

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _init_clob_client(self) -> None:
        """Initialise the py-clob-client for authenticated operations."""
        try:
            from py_clob_client.client import ClobClient

            kwargs: dict = {
                "key": self.config.private_key,
                "chain_id": self.config.chain_id,
            }
            if self.config.funder_address:
                kwargs["funder"] = self.config.funder_address
                kwargs["signature_type"] = self.config.signature_type

            self._clob_client = ClobClient(
                self.clob_url,
                **kwargs,
            )
            logger.info("Authenticated CLOB client initialised")
        except ImportError:
            logger.warning(
                "py-clob-client not installed; trading disabled. "
                "Install with: pip install py-clob-client"
            )
        except Exception as exc:
            logger.error("Failed to initialise CLOB client: %s", exc)

    # ------------------------------------------------------------------
    # Market discovery (Gamma API)
    # ------------------------------------------------------------------

    def get_active_markets(
        self,
        limit: int = 200,
        min_liquidity: float = 1000.0,
    ) -> list[Market]:
        """Fetch active, liquid markets from the Gamma API."""
        markets: list[Market] = []
        offset = 0

        while len(markets) < limit:
            page_size = min(_GAMMA_PAGE_SIZE, limit - len(markets))
            params = {
                "active": "true",
                "closed": "false",
                "limit": page_size,
                "offset": offset,
                "order": "liquidityNum",
                "ascending": "false",
            }
            try:
                resp = self._session.get(
                    f"{self.gamma_url}/markets", params=params, timeout=15
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception as exc:
                logger.error("Gamma API request failed: %s", exc)
                break

            if not data:
                break

            for raw in data:
                market = self._parse_gamma_market(raw)
                if market and market.liquidity >= min_liquidity:
                    markets.append(market)

            offset += page_size
            if len(data) < page_size:
                break

        logger.info("Fetched %d active markets", len(markets))
        return markets

    def get_events(self, limit: int = 50) -> list[dict]:
        """Fetch events (groups of related markets) from the Gamma API."""
        try:
            resp = self._session.get(
                f"{self.gamma_url}/events",
                params={
                    "active": "true",
                    "closed": "false",
                    "limit": limit,
                    "order": "liquidityNum",
                    "ascending": "false",
                },
                timeout=15,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            logger.error("Failed to fetch events: %s", exc)
            return []

    def get_markets_for_event(self, event_slug: str) -> list[Market]:
        """Get all markets belonging to a single event."""
        try:
            resp = self._session.get(
                f"{self.gamma_url}/markets",
                params={"event_slug": event_slug, "closed": "false"},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            return [m for raw in data if (m := self._parse_gamma_market(raw))]
        except Exception as exc:
            logger.error("Failed to fetch markets for event %s: %s", event_slug, exc)
            return []

    # ------------------------------------------------------------------
    # Pricing (CLOB API)
    # ------------------------------------------------------------------

    def get_midpoint(self, token_id: str) -> float:
        """Get the midpoint price for a token."""
        try:
            resp = self._session.get(
                f"{self.clob_url}/midpoint",
                params={"token_id": token_id},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            return float(data.get("mid", 0))
        except Exception as exc:
            logger.debug("Failed to get midpoint for %s: %s", token_id, exc)
            return 0.0

    def get_price(self, token_id: str, side: str = "buy") -> float:
        """Get the best price on a given side."""
        try:
            resp = self._session.get(
                f"{self.clob_url}/price",
                params={"token_id": token_id, "side": side},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            return float(data.get("price", 0))
        except Exception as exc:
            logger.debug("Failed to get price for %s: %s", token_id, exc)
            return 0.0

    def get_orderbook(self, token_id: str) -> OrderBook:
        """Fetch the full order book for a token."""
        try:
            resp = self._session.get(
                f"{self.clob_url}/book",
                params={"token_id": token_id},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            return self._parse_orderbook(token_id, data)
        except Exception as exc:
            logger.debug("Failed to get orderbook for %s: %s", token_id, exc)
            return OrderBook(token_id=token_id)

    def get_prices_batch(self, token_ids: list[str]) -> dict[str, float]:
        """Fetch midpoint prices for multiple tokens efficiently."""
        prices: dict[str, float] = {}
        # CLOB API supports individual price endpoints; batch via rapid sequential calls
        for tid in token_ids:
            prices[tid] = self.get_midpoint(tid)
            time.sleep(0.05)  # Respect rate limits
        return prices

    # ------------------------------------------------------------------
    # Order management (requires authenticated CLOB client)
    # ------------------------------------------------------------------

    def place_market_order(
        self,
        token_id: str,
        side: str,
        amount: float,
    ) -> Optional[dict]:
        """Place a FOK market order. `amount` is in USD for buys, shares for sells."""
        if not self._clob_client:
            logger.error("Cannot place order: CLOB client not initialised")
            return None
        try:
            from py_clob_client.order_builder.constants import BUY, SELL

            order_side = BUY if side.upper() == "BUY" else SELL
            resp = self._clob_client.create_and_post_order(
                {
                    "tokenID": token_id,
                    "side": order_side,
                    "price": 0.5,  # Market order – will be matched at best available
                    "size": amount,
                    "type": "FOK",
                }
            )
            return resp
        except Exception as exc:
            logger.error("Order failed: %s", exc)
            return None

    def place_limit_order(
        self,
        token_id: str,
        side: str,
        price: float,
        size: float,
    ) -> Optional[dict]:
        """Place a GTC limit order."""
        if not self._clob_client:
            logger.error("Cannot place order: CLOB client not initialised")
            return None
        try:
            from py_clob_client.order_builder.constants import BUY, SELL

            order_side = BUY if side.upper() == "BUY" else SELL
            resp = self._clob_client.create_and_post_order(
                {
                    "tokenID": token_id,
                    "side": order_side,
                    "price": price,
                    "size": size,
                    "type": "GTC",
                }
            )
            return resp
        except Exception as exc:
            logger.error("Limit order failed: %s", exc)
            return None

    def cancel_order(self, order_id: str) -> bool:
        """Cancel an open order."""
        if not self._clob_client:
            return False
        try:
            self._clob_client.cancel(order_id)
            return True
        except Exception as exc:
            logger.error("Cancel failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _parse_gamma_market(self, raw: dict) -> Optional[Market]:
        """Parse a Gamma API market response into our Market model."""
        try:
            tokens: list[Token] = []

            # Gamma API nests token info inside clobTokenIds / outcomePrices
            clob_ids = raw.get("clobTokenIds", "")
            outcomes = raw.get("outcomes", "")
            prices_raw = raw.get("outcomePrices", "")

            if isinstance(clob_ids, str):
                clob_ids = [x.strip() for x in clob_ids.strip("[]").split(",") if x.strip()]
            if isinstance(outcomes, str):
                outcomes = [x.strip().strip('"') for x in outcomes.strip("[]").split(",") if x.strip()]
            if isinstance(prices_raw, str):
                prices_raw = [x.strip() for x in prices_raw.strip("[]").split(",") if x.strip()]

            for i, tid in enumerate(clob_ids):
                tid = tid.strip('"')
                outcome_name = outcomes[i] if i < len(outcomes) else f"Outcome {i}"
                price = float(prices_raw[i]) if i < len(prices_raw) else 0.0
                tokens.append(Token(token_id=tid, outcome=outcome_name, price=price))

            return Market(
                condition_id=raw.get("conditionId", raw.get("condition_id", "")),
                question=raw.get("question", ""),
                slug=raw.get("slug", ""),
                tokens=tokens,
                active=raw.get("active", True),
                closed=raw.get("closed", False),
                volume=float(raw.get("volumeNum", raw.get("volume", 0)) or 0),
                liquidity=float(raw.get("liquidityNum", raw.get("liquidity", 0)) or 0),
                end_date=raw.get("endDate", raw.get("end_date_iso", "")),
                category=raw.get("category", ""),
                event_slug=raw.get("eventSlug", raw.get("event_slug", "")),
                group_slug=raw.get("groupItemTitle", raw.get("group_slug", "")),
            )
        except Exception as exc:
            logger.debug("Failed to parse market: %s", exc)
            return None

    @staticmethod
    def _parse_orderbook(token_id: str, data: dict) -> OrderBook:
        """Parse a raw CLOB orderbook response."""
        bids = [
            OrderBookLevel(price=float(b["price"]), size=float(b["size"]))
            for b in data.get("bids", [])
        ]
        asks = [
            OrderBookLevel(price=float(a["price"]), size=float(a["size"]))
            for a in data.get("asks", [])
        ]
        # Sort bids descending, asks ascending
        bids.sort(key=lambda x: x.price, reverse=True)
        asks.sort(key=lambda x: x.price)
        return OrderBook(token_id=token_id, bids=bids, asks=asks)
