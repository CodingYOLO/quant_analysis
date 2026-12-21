"""Data access boundary. The only implementation in this phase is synthetic MOCK data."""

from __future__ import annotations

from typing import Protocol


class DataAccess(Protocol):
    def market_overview(self) -> dict: ...

    def stock_quote(self, code: str) -> dict: ...


class MockDataAccess:
    """Fixed synthetic fixtures. No network, files, credentials, or real symbols."""

    def market_overview(self) -> dict:
        return {
            "data_kind": "MOCK",
            "source": "built-in synthetic fixture",
            "as_of": "SYNTHETIC",
            "unit": {"turnover": "simulated CNY 100 million", "change_pct": "%"},
            "market": {"rising": 3100, "falling": 1900, "turnover": 12500,
                       "index_change_pct": 1.2},
            "notice": "MOCK ONLY — not actual A-share market data or investment advice",
        }

    def stock_quote(self, code: str) -> dict:
        quotes = {
            "MOCK-A": {"price": 12.5, "change_pct": 2.0, "volume": 1000000},
            "MOCK-B": {"price": 23.0, "change_pct": -1.0, "volume": 800000},
        }
        if code not in quotes:
            raise ValueError("Unknown synthetic symbol; use MOCK-A or MOCK-B")
        return {
            "data_kind": "MOCK",
            "source": "built-in synthetic fixture",
            "as_of": "SYNTHETIC",
            "unit": {"price": "simulated CNY/share", "change_pct": "%", "volume": "simulated shares"},
            "symbol": code,
            "quote": quotes[code],
            "notice": "MOCK ONLY — not an actual security or investment advice",
        }
