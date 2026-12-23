"""Website-only adapter for normalized, completed 1-minute bars. No data acquisition."""
import math

import pandas as pd

from app.strategy.mcp_p1_local import indicator_snapshot
from mcp_server.batch_output import symbols_for
from mcp_server.closed_research import _require
from mcp_server.p0_preview import SHANGHAI

PERIODS = (1, 5, 15, 30, 60)


def _grid(days, through):
    _require(1 <= len(days) <= 30 and sorted(set(days)) == days)
    times = []
    for day in days:
        d = pd.to_datetime(day, format="%Y%m%d").tz_localize(SHANGHAI)
        _require(d.weekday() < 5 and d.strftime("%Y%m%d") == day)
        for half in (570, 780):
            times.extend(pd.date_range(d + pd.Timedelta(minutes=half+1), periods=120, freq="min"))
    return pd.DatetimeIndex([t for t in times if t <= through])


def study_minutes(frame, code, confirmed_sessions, *, through, now):
    """Caller supplies consecutive calendar sessions and the exact last closed minute.
    Input uses Shanghai end labels, shares, CNY and incremental size. Reject the
    watchlist snapshot store, daily H/L, interpolation and unverified adjustments.
    """
    _require(frame.attrs.get("data_kind") in {"MOCK","REAL_LOCAL_CACHE"}
             and frame.attrs.get("layout") == "exchange_minute_end_unadjusted_shares_cny"
             and symbols_for([code], {"etf"}) == [code])
    _require(through.tzinfo is not None and now.tzinfo is not None and through <= now)
    end = through.astimezone(SHANGHAI)
    _require(end.strftime("%Y%m%d") == confirmed_sessions[-1])
    times = _grid(confirmed_sessions, end)
    _require(len(times) > 0 and times[-1] == end and len(frame) == len(times)
             and frame.columns.is_unique and isinstance(frame.index, pd.DatetimeIndex)
             and frame.index.tz is not None and frame.index.tz_convert(SHANGHAI).equals(times)
             and frame.ts_code.notna().all() and frame.ts_code.eq(code).all())
    columns = ("open","high","low","close","vol","amount")
    bars = frame[list(columns)].copy()
    _require(all(pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series)
                 and series.notna().all() and series.map(math.isfinite).all()
                 for _, series in bars.items()))
    _require((bars.low>0).all() and (bars.vol>=0).all() and (bars.amount>=0).all()
             and (bars.vol % 1 == 0).all() and (bars.vol.eq(0) == bars.amount.eq(0)).all()
             and (bars.high>=bars[["open","close"]].max(axis=1)).all()
             and (bars.low<=bars[["open","close"]].min(axis=1)).all()
             and (bars.amount >= bars.low * bars.vol - .01).all()
             and (bars.amount <= bars.high * bars.vol + .01).all())
    result = {}
    # Each 120-minute session is divisible by every period. No bar crosses lunch.
    for width in PERIODS:
        size = len(bars)//width
        if not size:
            result[width] = dict(available=False)
            continue
        subset = bars.iloc[:size*width]
        aggregated = subset.groupby([i//width for i in range(len(subset))]).agg(
            dict(open="first", high="max", low="min", close="last", vol="sum", amount="sum"))
        values = indicator_snapshot(aggregated)
        for window in (5, 10, 20, 60):
            if size < window:
                values["ma"][f"ma{window}"] = None
        for key, count in (("macd_12_26_9",34), ("boll_20_2",20), ("kdj_9_3_3",9)):
            if size < count:
                values[key] = None
        result[width] = dict(available=True, count=size, end=times[size*width-1].isoformat(),
                             skipped_partial_minutes=len(bars)-size*width,
                             latest=aggregated.iloc[-1].to_dict(), indicators=values)
    return dict(data_kind=frame.attrs["data_kind"], source="injected standardized 1-minute",
                symbol=code, through=end.isoformat(), live=False, adjustment="none", periods=result)
