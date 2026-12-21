"""Common time evidence for MCP. This module performs no reads, writes or polling."""
from __future__ import annotations

from datetime import datetime
from math import isfinite

from mcp_server.p0_preview import SHANGHAI, market_state

# Every category requires an explicit schedule, not a universal TTL.
CLOSED = {"daily", "screen", "indicators", "chips", "lhb", "daily_flow"}
TICK = {"quote", "breadth", "sector", "active_flow"}


def observation(kind: str, *, now: datetime, stamp: float | None = None,
                required_day: str | None = None, actual_day: str | None = None,
                complete: bool = True, provisional: bool = False,
                due: datetime | None = None) -> dict:
    """Daily targets come from a calendar. Event targets come from the publication schedule."""
    if now.tzinfo is None:
        raise ValueError("timezone required")
    valid = isinstance(stamp, (int, float)) and not isinstance(stamp, bool) and isfinite(stamp)
    age = now.timestamp() - stamp if valid else None
    result = {"category": kind, "observed_at": now.isoformat(timespec="seconds"),
              "required_day": required_day, "actual_day": actual_day,
              "age_seconds": round(age, 3) if age is not None else None,
              "provisional": provisional}
    if not complete:
        reason = "incomplete"
    elif age is not None and age < 0:
        reason = "future_timestamp"
    elif kind in TICK:
        reason = "timestamp_unknown" if age is None else ("recent" if age <= 300 else "stale")
    elif kind in CLOSED:
        if not required_day or not actual_day:
            reason = "calendar_or_date_unknown"
        elif provisional:
            reason = "provisional"
        else:
            reason = "closed" if required_day == actual_day else "session_mismatch"
    elif kind in {"news", "macro", "disclosure"}:
        if age is None or due is None or due.tzinfo is None:
            reason = "publication_schedule_unknown"
        else:
            reason = "as_published" if now < due else "update_due"
    else:
        raise ValueError("unreviewed freshness category")
    return {**result, "state": reason, "usable": reason in {"recent", "closed", "as_published"}}


def session_evidence(now: datetime, trade_day: bool | None) -> dict:
    state = market_state(now, trade_day)
    day = now.astimezone(SHANGHAI)
    if trade_day is False:
        state["closure"] = "weekend" if day.weekday() >= 5 else "holiday_or_exchange_closure"
    return state


def tick_evidence(now: datetime, row: dict, *, kind="quote") -> dict:
    def positive(key):
        value = row.get(key)
        return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value > 0

    valid = positive("price") and positive("prev_close")
    if kind == "active_flow":
        valid = valid and all(isinstance(row.get(k), (int, float)) and not isinstance(row[k], bool)
                              and isfinite(row[k]) and row[k] >= 0 for k in ("inner", "outer"))
        valid = valid and row["inner"] + row["outer"] > 0
    return observation(kind, now=now, stamp=row.get("ts"), complete=valid, provisional=True)
