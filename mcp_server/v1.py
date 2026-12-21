"""Shared release allowlist. Change only in a separately approved release."""
from __future__ import annotations

ENABLED: frozenset[str] = frozenset()
TOOLS = {
    "rules": "describe_screen_rules",
    "market": "get_market_overview",
    "research": "get_sector_rankings",
    "quotes": "get_batch_quotes",
    "screen": "screen_cached_stocks",
}
FACTORS = ("rps120_ge70", "rps50_ge70", "ma20_up", "above_ma20", "ma_bull_full", "sector_strong")


def validate(features):
    scopes = frozenset(features)
    if scopes - TOOLS.keys() - SCREEN_VIEWS.keys() - {"etf", "concept", "flow", "screen_changes"}:
        raise ValueError("unknown V1 scope")
    if "etf" in scopes and "quotes" not in scopes:
        raise ValueError("ETF requires batch scope")
    if "flow" in scopes and not scopes & {"research", "concept"}:
        raise ValueError("flow requires industry or concept scope")
    if len(scopes & SCREEN_VIEWS.keys()) > 1:
        raise ValueError("choose one screen disclosure level")
    if "screen_changes" in scopes and screen_view(scopes) not in {"candidates", "detail"}:
        raise ValueError("intraday changes require candidates or detail")
    return scopes


# Reviewed public rule labels only. The Web suite verifies against _FACTOR_INDEX.
RULES = dict(zip(FACTORS, (
    "RPS120≥70", "RPS50≥70", "MA20拐头向上", "站上MA20(机构生命线)",
    "均线多头排列(5>10>20>60)", "板块走强(行业RPS中位≥55)",
), strict=True))
SCREEN_VIEWS = {"screen_count": "count", "screen_candidates": "candidates", "screen": "detail"}


def screen_view(scopes):
    return next((v for k, v in SCREEN_VIEWS.items() if k in scopes), None)


def tool_enabled(key, scopes):
    if key == "research":
        return bool(scopes & {"research", "concept"})
    if key == "screen":
        return screen_view(scopes) is not None
    return key in scopes


def check_breadth(body):
    """Reject incompatible server releases before exposing any market response."""
    def only(obj, fields):
        return isinstance(obj, dict) and obj.keys() <= set(fields.split())

    if (not only(body, "data_kind source coverage trade_date quality timeliness warnings provisional "
                       "status available sample_at_epoch live overview")
            or body.get("data_kind") not in {"REAL", "MOCK"}
            or not only(body.get("coverage"), "snapshot_a_shares included coverage_ratio excluded_merged "
                        "excluded_invalid_or_stale excluded_stale excluded_halted_or_no_trade volume_unknown "
                        "oldest_epoch latest_epoch max_age_seconds denominator")
            or not only(body.get("status"), "data_kind market_state clock_phase trade_day_confirmed "
                        "query_time_shanghai freshness feed_running source closure fullpush_updated_at_utc")
            or not only(body.get("overview"), "stock_count breadth")
            or not only(body["overview"].get("breadth"), "up down flat up_ratio")):
        raise RuntimeError("Unrecognized breadth contract")
    if (not isinstance(body.get("warnings", []), list)
            or any(not isinstance(w, str) or len(w) > 180 for w in body.get("warnings", []))
            or any(isinstance(v, (list, dict)) for obj in (body["coverage"], body["status"])
                   for v in obj.values())
            or any(isinstance(v, (list, dict)) for k, v in body.items()
                   if k not in {"overview", "coverage", "status", "warnings"})):
        raise RuntimeError("Unexpected nested breadth data")
    stats, coverage = body["overview"]["breadth"], body["coverage"]
    counts = [stats.get(k) for k in ("up", "down", "flat")]
    n, total = coverage.get("included"), coverage.get("snapshot_a_shares")
    if (any(type(v) is not int or v < 0 for v in [*counts, n, total])
            or sum(counts) != n or n > total or body["overview"].get("stock_count") != n
            or stats.get("up_ratio") != (round(counts[0] / n, 6) if n else None)
            or coverage.get("coverage_ratio") != (round(n / total, 6) if total else None)):
        raise RuntimeError("Invalid breadth counts or ratios")
    return body
