"""P0 read-only response builders, tested with MOCK input and not exposed as real tools.

The planned production adapter may pass copies of existing Web memory into these
functions after separate review. Nothing here imports the Web app or opens a socket.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Callable, Iterable
from zoneinfo import ZoneInfo


SHANGHAI = ZoneInfo("Asia/Shanghai")
CODE = re.compile(r"\d{6}\.(?:SH|SZ|BJ)\Z")
QUOTE_FIELDS = ("name", "price", "pct_chg", "open", "high", "low", "prev_close", "vol", "amount", "ts")
MAX_BATCH = 8
MAX_SECTORS = 10
MAX_HISTORY_POINTS = 64


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _iso(epoch: float | None) -> str | None:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds") if epoch else None


def market_state(now: datetime, trade_day: bool | None) -> dict:
    """Separate clock phase from a calendar-confirmed market state."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must include a timezone")
    local = now.astimezone(SHANGHAI)
    hm = local.hour * 60 + local.minute
    if hm < 9 * 60 + 15:
        phase = "pre_market"
    elif hm < 9 * 60 + 25:
        phase = "opening_auction"
    elif hm < 9 * 60 + 30:
        phase = "pre_open"
    elif hm < 11 * 60 + 30:
        phase = "continuous_am"
    elif hm < 13 * 60:
        phase = "lunch_break"
    elif hm < 14 * 60 + 57:
        phase = "continuous_pm"
    elif hm < 15 * 60:
        phase = "closing_auction"
    else:
        phase = "after_close"
    state = phase if trade_day is True else ("non_trading_day" if trade_day is False else "unknown")
    return {"market_state": state, "clock_phase": phase, "trade_day_confirmed": trade_day,
            "query_time_shanghai": local.isoformat(timespec="seconds")}


def source_status(*, now: datetime, trade_day: bool | None, running: bool,
                  source: str, snapshot_updated_at: float | None,
                  fullpush_updated_at: float | None) -> dict:
    """Do not infer healthy fullpush from an updated fallback snapshot."""
    state = market_state(now, trade_day)
    epoch_now = now.timestamp()
    snapshot_age = round(epoch_now - snapshot_updated_at, 1) if snapshot_updated_at else None
    fullpush_age = round(epoch_now - fullpush_updated_at, 1) if fullpush_updated_at else None
    snapshot_recent = snapshot_age is not None and 0 <= snapshot_age <= 15
    fullpush_recent = fullpush_age is not None and 0 <= fullpush_age <= 15
    feed_recent = bool(running and fullpush_recent)
    live = bool(state["market_state"] in ("continuous_am", "continuous_pm", "opening_auction", "closing_auction")
                and source == "全推" and feed_recent and snapshot_recent)
    return {**state, "source": source or "unknown", "feed_running": running,
            "snapshot_updated_at_utc": _iso(snapshot_updated_at),
            "fullpush_updated_at_utc": _iso(fullpush_updated_at),
            "snapshot_age_seconds": snapshot_age, "fullpush_age_seconds": fullpush_age,
            "fullpush_recent_within_15s": feed_recent,
            "freshness": "live" if live else ("recent_unverified" if snapshot_recent else "stale_or_missing")}


def market_overview(stock_rows: Iterable[dict], *, breadth_only: bool = False) -> dict:
    """Aggregate already-filtered A-stock rows; no provider or cache access."""
    rows = list(stock_rows)
    pcts = [_number(row.get("pct_chg")) for row in rows]
    good = [pct for pct in pcts if pct is not None]
    counts = {"up": sum(pct > 0 for pct in good), "down": sum(pct < 0 for pct in good),
              "flat": sum(pct == 0 for pct in good)}
    if breadth_only:
        return {"stock_count": len(good), "breadth": {
            **counts, "up_ratio": round(counts["up"] / len(good), 6) if good else None}}
    limit_up = limit_down = 0
    limit_coverage = 0
    buy_yi = sell_yi = 0.0
    flow_coverage = 0
    for row in rows:
        price = _number(row.get("price"))
        up = _number(row.get("limit_up"))
        down = _number(row.get("limit_down"))
        if price is not None and up and down:
            limit_coverage += 1
            limit_up += round(price, 2) >= round(up, 2)
            limit_down += round(price, 2) <= round(down, 2)
        inner = _number(row.get("inner"))
        outer = _number(row.get("outer"))
        if price is not None and inner is not None and outer is not None and inner + outer > 0:
            flow_coverage += 1
            buy_yi += outer * price / 1e6
            sell_yi += inner * price / 1e6
    return {
        "stock_count": len(rows), "valid_pct_count": len(good),
        "breadth": {**counts, "missing": len(rows) - len(good),
                    "limit_up": limit_up if limit_coverage == len(rows) and rows else None,
                    "limit_down": limit_down if limit_coverage == len(rows) and rows else None},
        "active_flow_estimate": ({"buy_yi": round(buy_yi, 2), "sell_yi": round(sell_yi, 2),
                                  "net_yi": round(buy_yi - sell_yi, 2), "covered_stocks": flow_coverage,
                                  "caliber": "L1 outer/inner volume times price; estimated active trading, not main-fund flow"}
                                 if flow_coverage else None),
        "turnover": None, "turnover_note": "raw amount units and cross-source consistency require verification"
    }


def sector_active_flow(stock_rows: Iterable[dict], industry_by_code: dict[str, str],
                       *, limit: int = MAX_SECTORS) -> dict:
    """Aggregate existing L1 active-flow fields by trusted cached industry mapping."""
    if not 1 <= limit <= MAX_SECTORS:
        raise ValueError("sector limit must be 1..10")
    groups: dict[str, dict] = {}
    for row in stock_rows:
        industry = industry_by_code.get(str(row.get("ts_code") or ""))
        price, inner, outer = (_number(row.get(key)) for key in ("price", "inner", "outer"))
        if not industry or price is None or inner is None or outer is None or inner + outer <= 0:
            continue
        entry = groups.setdefault(industry, {"industry": industry, "stocks": 0, "net_yi": 0.0})
        entry["stocks"] += 1
        entry["net_yi"] += (outer - inner) * price / 1e6
    ranked = [{**entry, "net_yi": round(entry["net_yi"], 2)} for entry in groups.values() if entry["stocks"] >= 3]
    ranked.sort(key=lambda entry: (-entry["net_yi"], entry["industry"]))
    return {"rows": ranked[:limit], "total_sectors": len(ranked), "record_count": min(limit, len(ranked)),
            "is_estimate": True, "unit": "CNY 100 million",
            "caliber": "L1 outer minus inner volume times price; not official main-fund flow"}


def intraday_history(entries: Iterable[tuple[float, dict]], *, now: datetime,
                     minutes: int, names: list[str], limit: int = MAX_HISTORY_POINTS) -> dict:
    """Select existing timestamped deque samples without filling missing intervals."""
    if not 1 <= minutes <= 60 or not 1 <= limit <= MAX_HISTORY_POINTS:
        raise ValueError("minutes must be 1..60 and limit must be 1..64")
    if len(names) > 5 or len(set(names)) != len(names) or any(not name or len(name) > 40 for name in names):
        raise ValueError("at most five distinct short sector names")
    all_entries = list(entries)
    cutoff = now.timestamp() - minutes * 60
    eligible = [(ts, values) for ts, values in all_entries if cutoff <= ts <= now.timestamp()]
    selected = eligible[-limit:]
    points = [{"time_utc": _iso(ts), "values": {name: _number(values.get(name)) for name in names}}
              for ts, values in selected]
    return {"requested_minutes": minutes, "record_count": len(points), "points": points,
            "available_start_utc": _iso(all_entries[0][0]) if all_entries else None,
            "available_end_utc": _iso(all_entries[-1][0]) if all_entries else None,
            "truncated": len(eligible) > limit,
            "complete_window": bool(all_entries and all_entries[0][0] <= cutoff and points and len(eligible) <= limit),
            "note": "in-memory sampled history only; missing points and values are not imputed"}


def batch_quotes(codes: list[str], snapshot_get: Callable[[str], dict | None]) -> dict:
    """Prepare a small batch from existing memory; never fetch absent symbols."""
    if not 1 <= len(codes) <= MAX_BATCH:
        raise ValueError("batch size must be 1..8")
    normalized = [code.strip().upper() for code in codes]
    if len(set(normalized)) != len(normalized) or any(not CODE.fullmatch(code) for code in normalized):
        raise ValueError("use distinct canonical codes only")
    rows = []
    for code in normalized:
        raw = snapshot_get(code)
        rows.append({"symbol": code, "available": isinstance(raw, dict),
                     "quote": {key: raw[key] for key in QUOTE_FIELDS if key in raw} if isinstance(raw, dict) else None})
    return {"rows": rows, "record_count": len(rows), "max_batch": MAX_BATCH,
            "note": "missing symbols remain missing; instrument type is unverified"}
