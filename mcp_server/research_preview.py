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


def scoped_rankings(rows, industry_map, concept_map, *, now_epoch, flow=False, history=(), weakest=False):
    """Price samples need no order-flow permission. Inputs are filtered L1 copies.

    History must be verified by the caller, never the mixed-origin Web deque.
    """
    from mcp_server.freshness import tick_evidence

    if len(rows) > 10000 or len(history) > 1024:
        raise ValueError("oversized ranking inputs")
    by_code = {r["ts_code"]: r for r in rows}
    if len(by_code) != len(rows):
        raise ValueError("duplicate quote in sample")
    if concept_map is not None:
        # The website's weekly reader produces lists, sometimes with repeated
        # codes. Use exactly the same distinct members in price and flow ranks.
        concept_map = {name: tuple(dict.fromkeys(members))
                       for name, members in concept_map.items()}
    result = {"history": "snapshot only, persistence unknown",
              "coverage": {"recent_quote_rows": len(rows)},
              "caliber": "Equal-weight pct change; eligible / mapped members. Concepts may overlap."}
    valid = []
    if flow:
        current = datetime.fromtimestamp(now_epoch, timezone.utc)
        valid = [{**r, "name": ""} for r in rows
                 if tick_evidence(current, r, kind="active_flow")["usable"]
                 and r["inner"] > 0 and r["outer"] > 0]
        # The existing parser also maps a missing side to 0. Do not infer a
        # one-sided trade or capital flow from an ambiguous zero.
        result["coverage"]["valid_flow_rows"] = len(valid)
        result["flow_caliber"] = ("Estimated active net (100 million CNY) = sum((outer - inner) * price / 1e6), "
                                  "assuming lots of 100. Not institutional flow. Price sample may differ.")
    for key, mapping in (("industry", industry_map), ("concept", concept_map)):
        if mapping is None:
            continue
        groups = {}
        flows = []
        if key == "industry":
            for code, name in mapping.items():
                if name:
                    groups.setdefault(name, set()).add(code)
            if valid:
                flows = sector_board(pd.DataFrame(valid), mapping)
        else:
            groups = mapping
            if valid and mapping:
                flows = concept_flow_ranking(valid, mapping, top=len(mapping))
        flow_by_name = {r[key]: r for r in flows}
        ranked = []
        for name, members in groups.items():
            values = [by_code[c]["pct_chg"] for c in members if c in by_code]
            if len(values) < 3:
                continue
            avg = round(math.fsum(values) / len(values), 2)
            item = {key: name, "avg_pct": avg, "n": len(values),
                    "up_ratio": round(sum(p > 0 for p in values) / len(values), 6),
                    "coverage_ratio": round(len(values) / len(members), 6)}
            if flow:
                hit = flow_by_name.get(name)
                net = hit["net_yi"] if hit else None
                item.update(net_yi=net, flow_n=hit["n"] if hit else None,
                            price_flow="unknown" if not net or not avg else
                            "aligned" if net * avg > 0 else "divergent")
            ranked.append(item)
        direction = 1 if weakest else -1
        result[key + "_strength"] = sorted(ranked, key=lambda r: (direction*r["avg_pct"], r[key]))[:5]
        result["coverage"][key + "_groups"] = len(groups)
        result["coverage"][key + "_rankable"] = len(ranked)
        if flow:
            for sign, suffix in ((1, "_active_inflow"), (-1, "_active_outflow")):
                selected = sorted((r for r in flows if r["net_yi"] * sign > 0),
                                  key=lambda r: (-sign * r["net_yi"], r[key]))[:5]
                field_name = "concept_active_flow" if key == "concept" and sign == 1 else key + suffix
                result[field_name] = [{field: r[field] for field in (key, "net_yi", "avg_pct", "n")}
                                      for r in selected]
            if key == "industry" and history:
                trends = [_trajectory(history, r[key], now_epoch) for r in result["industry_strength"]]
                result["industry_flow_history"] = trends
                if any(t["complete_samples"] for t in trends):
                    result["history"] = "verified windows only; no inference of transfers between groups"
    return result
