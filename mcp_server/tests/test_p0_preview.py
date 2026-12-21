"""P0 builders use only synthetic fixtures and never contact production."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from mcp_server.p0_preview import (
    batch_quotes, intraday_history, market_overview, market_state,
    sector_active_flow, source_status,
)


def _utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 21, hour, minute, tzinfo=timezone.utc)


def test_calendar_unknown_does_not_become_open_market() -> None:
    assert market_state(_utc(1, 45), None)["market_state"] == "unknown"
    assert market_state(_utc(1, 45), True)["market_state"] == "continuous_am"
    assert market_state(_utc(1, 45), False)["market_state"] == "non_trading_day"
    assert market_state(_utc(3, 45), True)["market_state"] == "lunch_break"
    assert market_state(_utc(6, 58), True)["market_state"] == "closing_auction"
    with pytest.raises(ValueError):
        market_state(datetime(2026, 12, 21, 9, 45), True)


def test_source_health_distinguishes_fullpush_from_fallback() -> None:
    now = _utc(1, 45)
    epoch = now.timestamp()
    fresh = source_status(now=now, trade_day=True, running=True, source="全推",
                          snapshot_updated_at=epoch - 2, fullpush_updated_at=epoch - 3)
    assert fresh["freshness"] == "live"
    fallback = source_status(now=now, trade_day=True, running=True, source="新浪兜底",
                             snapshot_updated_at=epoch - 2, fullpush_updated_at=epoch - 120)
    assert fallback["freshness"] == "recent_unverified"
    unknown_calendar = source_status(now=now, trade_day=None, running=True, source="全推",
                                     snapshot_updated_at=epoch - 2, fullpush_updated_at=epoch - 3)
    assert unknown_calendar["freshness"] != "live"
    future = source_status(now=now, trade_day=True, running=True, source="全推",
                           snapshot_updated_at=epoch + 20, fullpush_updated_at=epoch + 20)
    assert future["freshness"] == "stale_or_missing"


def test_market_breadth_and_estimated_sector_flow_are_bounded() -> None:
    rows = [
        {"ts_code": "600001.SH", "pct_chg": 1.0, "price": 10, "limit_up": 11, "limit_down": 9,
         "inner": 100000, "outer": 200000},
        {"ts_code": "600002.SH", "pct_chg": -1.0, "price": 20, "limit_up": 22, "limit_down": 18,
         "inner": 200000, "outer": 100000},
        {"ts_code": "600003.SH", "pct_chg": 0.0, "price": 30, "limit_up": 33, "limit_down": 27,
         "inner": 100000, "outer": 200000},
    ]
    overview = market_overview(rows)
    assert overview["breadth"] == {"up": 1, "down": 1, "flat": 1, "missing": 0,
                                   "limit_up": 0, "limit_down": 0}
    assert overview["turnover"] is None
    mapping = {row["ts_code"]: "MOCK行业" for row in rows}
    sector = sector_active_flow(rows, mapping)
    assert sector["record_count"] == 1
    assert sector["is_estimate"] is True
    assert sector["rows"][0]["net_yi"] == 2.0
    with pytest.raises(ValueError):
        sector_active_flow(rows, mapping, limit=11)


def test_intraday_history_reports_partial_coverage_and_missing_values() -> None:
    now = _utc(2, 0)
    entries = [(now.timestamp() - 60 * n, {"MOCK行业": n}) for n in (8, 6, 4, 2, 0)]
    result = intraday_history(entries, now=now, minutes=15, names=["MOCK行业", "无数据"])
    assert result["record_count"] == 5
    assert result["complete_window"] is False
    assert result["points"][0]["values"]["无数据"] is None
    with pytest.raises(ValueError):
        intraday_history(entries, now=now, minutes=5, names=["a"] * 6)
    truncated = intraday_history(entries, now=now, minutes=15, names=["MOCK行业"], limit=2)
    assert truncated["truncated"] is True
    assert truncated["complete_window"] is False


def test_batch_is_small_validated_and_does_not_fetch_missing() -> None:
    seen = []

    def get(code):
        seen.append(code)
        return {"name": "MOCK", "price": 10, "ts": 1, "private": "never expose"} if code == "600001.SH" else None

    result = batch_quotes(["600001.sh", "510300.SH"], get)
    assert seen == ["600001.SH", "510300.SH"]
    assert result["rows"][0]["quote"] == {"name": "MOCK", "price": 10, "ts": 1}
    assert result["rows"][1]["available"] is False
    with pytest.raises(ValueError):
        batch_quotes(["600001.SH"] * 9, get)
    with pytest.raises(ValueError):
        batch_quotes(["600001.SH", "600001.SH"], get)
    with pytest.raises(ValueError):
        batch_quotes(["600001.SH,510300.SH"], get)
    assert seen == ["600001.SH", "510300.SH"]
