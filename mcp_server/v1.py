"""Shared release allowlist. Change only in a separately approved release."""
from __future__ import annotations

ENABLED: frozenset[str] = frozenset()
TOOLS = {
    "market": "get_market_overview",
    "research": "get_sector_rankings",
    "quotes": "get_batch_quotes",
    "screen": "screen_cached_stocks",
}
FACTORS = ("rps120_ge70", "rps50_ge70", "ma20_up", "above_ma20", "ma_bull_full", "sector_strong")


def validate(features):
    scopes = frozenset(features)
    if scopes - TOOLS.keys() - {"etf", "concept"}:
        raise ValueError("unknown V1 scope")
    if "etf" in scopes and "quotes" not in scopes:
        raise ValueError("ETF requires batch scope")
    if "concept" in scopes and "research" not in scopes:
        raise ValueError("concept requires sector scope")
    return scopes
