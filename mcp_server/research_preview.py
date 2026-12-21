"""Bounded market research summary from injected snapshot and history copies.

No network, provider, cache read/write or user-specific state. The Web adapter is
responsible for supplying A-share rows and already-loaded membership maps.
This is a local candidate, not an enabled astock_real tool.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

import pandas as pd

from app.strategy.realtime_fund import (
    concept_flow_ranking, fund_ranking, sector_board, trajectory_label,
)


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _utc(epoch: float | None) -> str | None:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds") if epoch else None


def _trajectory(entries: list[tuple[float, dict]], sector: str, now_epoch: float) -> dict:
    window = [(ts, values) for ts, values in entries[-64:]
              if now_epoch - 1800 <= ts <= now_epoch]
    values = [_number(row.get(sector)) for _, row in window]
    complete = (len(values) >= 4 and all(value is not None for value in values)
                and now_epoch - window[-1][0] <= 75
                and all(0 < b[0] - a[0] <= 75 for a, b in zip(window, window[1:])))
    label = trajectory_label(values) if complete else {"key": "unknown", "label": "", "tone": "neu"}
    first, last = (values[0], values[-1]) if complete else (None, None)
    return {"industry": sector, "sample_count": len(values), "complete_samples": complete,
            "start_time_utc": _utc(window[0][0]) if window else None,
            "end_time_utc": _utc(window[-1][0]) if window else None,
            "observed_span_minutes": round((window[-1][0] - window[0][0]) / 60, 1) if len(window) > 1 else 0,
            "first_net_yi": first, "last_net_yi": last,
            "change_net_yi": round(last - first, 2) if complete else None,
            "website_trajectory": label,
            "note": "L1 inner/outer active-flow estimate; missing samples are not zero-filled"}


def summarize_market_research(
    rows: list[dict], industry_map: dict[str, str], concept_map: dict[str, set[str]],
    sector_history: list[tuple[float, dict]], *, now_epoch: float,
    max_quote_age_seconds: int = 300, top: int = 5,
) -> dict:
    """Reuse website ranking functions; expose only small, freshness-checked lists.

    `rows` must already be A-share filtered. Rank strength among members with
    valid L1 active-flow values; coverage is explicit and never called complete.
    """
    if not 1 <= top <= 10 or not 1 <= max_quote_age_seconds <= 300:
        raise ValueError("invalid research limits")
    if not math.isfinite(now_epoch) or len(rows) > 10000 or len(sector_history) > 1024:
        raise ValueError("invalid research input")
    fresh: list[dict] = []
    for row in rows:
        ts, price = _number(row.get("ts")), _number(row.get("price"))
        if ts is not None and price is not None and price > 0 and 0 <= now_epoch - ts <= max_quote_age_seconds:
            fresh.append(row)
    valid = [row for row in fresh if _number(row.get("pct_chg")) is not None
             and (_number(row.get("inner")) or 0) >= 0 and (_number(row.get("outer")) or 0) >= 0
             and _number(row.get("inner")) is not None and _number(row.get("outer")) is not None
             and float(row["inner"]) + float(row["outer"]) > 0]
    frame = pd.DataFrame(valid)
    if frame.empty:
        industries: list[dict] = []
        concepts: list[dict] = []
        stocks: list[dict] = []
    else:
        industries = sector_board(frame, industry_map)
        concepts = concept_flow_ranking(valid, concept_map, top=max(1, len(concept_map))) if concept_map else []
        stocks = fund_ranking(frame, top=top * 2)
    inflow = [row for row in industries if row["net_yi"] > 0][:top]
    outflow = sorted((row for row in industries if row["net_yi"] < 0),
                     key=lambda row: row["net_yi"])[:top]
    names = list(dict.fromkeys(row["industry"] for row in inflow + outflow))
    return {
        "as_of_utc": _utc(now_epoch),
        "coverage": {"input_a_stock_rows": len(rows), "recent_quote_rows": len(fresh),
                     "excluded_stale_or_missing": len(rows) - len(fresh),
                     "valid_flow_rows": len(valid),
                     "industry_mapped_rows": sum(bool(industry_map.get(row["ts_code"])) for row in valid),
                     "industry_map_loaded": bool(industry_map),
                     "concept_map_loaded": bool(concept_map),
                     "flow_ranked_industries": len(industries),
                     "flow_ranked_concepts": len(concepts),
                     "max_quote_age_seconds": max_quote_age_seconds},
        "industry_strength": sorted(industries, key=lambda row: (-row["avg_pct"], row["industry"]))[:top],
        "concept_strength": sorted(concepts, key=lambda row: (-row["avg_pct"], row["concept"]))[:top],
        "industry_active_inflow": inflow,
        "industry_active_outflow": outflow,
        "concept_active_flow": [c for c in concepts if c["net_yi"] > 0][:top],
        "concept_active_outflow": [c for c in reversed(concepts) if c["net_yi"] < 0][:top],
        "stock_active_buy_leaders": stocks,
        "industry_flow_history": [_trajectory(sector_history, name, now_epoch) for name in names],
        "caliber": ("Ranks reuse website sector_board, concept_flow_ranking and fund_ranking; "
                    "L1 inner/outer flow is an estimate, not official main-fund flow. "
                    "Strength is average pct change among flow-covered recent members; "
                    "concepts may overlap and website overlap filtering applies."),
        "notice": "Research leads only; no pullback or buy signal without historical indicators and risk checks.",
    }
