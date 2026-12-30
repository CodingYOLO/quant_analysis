"""Report-only interpretation of the site's TuShare moneyflow_hsgt daily total."""
from __future__ import annotations

import math
from datetime import datetime

import pandas as pd

from app.macro.adapters.ts_flow import NorthboundAdapter


def daily_amounts(frame, day: str) -> tuple[float | None, float | None]:
    """Return (historical net, turnover) in millions. Same convention as macro.
    No interpolation, no last-row fallback, no inference of the direction of a trade.
    """
    if frame is None or not {"trade_date", "north_money"}.issubset(frame.columns):
        return None, None
    if len(frame) != 1 or str(frame.trade_date.iloc[0]) != day:
        return None, None
    try:
        if datetime.strptime(day, "%Y%m%d").strftime("%Y%m%d") != day:
            return None, None
        raw = frame.north_money.iloc[0]
        if pd.api.types.is_bool(raw):
            return None, None
        value = float(raw)
    except (ValueError, TypeError, OverflowError):
        return None, None
    if not math.isfinite(value):
        return None, None
    if day < NorthboundAdapter._BREAK:
        return value, None
    return None, value if value >= 0 else None


def describe(net, turnover) -> tuple[str, str]:
    if turnover is not None and math.isfinite(turnover) and turnover >= 0:
        return f"成交额 {turnover / 100:,.2f} 亿元", "仅表征活跃度，不推断方向"
    if net is not None and math.isfinite(net):
        direction = "净买入" if net > 0 else ("净卖出" if net < 0 else "净额为零")
        return f"净额 {net / 100:+,.2f} 亿元", direction
    return "未核实", "不判断方向"
