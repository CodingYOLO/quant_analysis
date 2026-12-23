"""Bounded website-side studies. No provider, task, subscription or model access."""
from bisect import bisect_right
from datetime import datetime, timedelta
import math

import pandas as pd

from app.factors import core as factors
from app.strategy import mcp_p1_local as daily
from app.strategy.key_levels import build_key_levels
from mcp_server.batch_output import symbols_for
from mcp_server.closed_research import _require, _version
from mcp_server.factor_screen_preview import cached_session
from mcp_server.p0_preview import SHANGHAI
from mcp_server.stock_study import _calendar, _next_open, _Partitions


def series(bars, ends, limit):
    """Compute once on the entire causal prefix. Slice only after all recurrences."""
    _require(type(limit) is int and 1 <= limit <= 120 and len(bars) == len(ends)
             and 0 < len(bars) <= 7200 and ends == sorted(set(ends)))
    c = bars.close.astype(float).reset_index(drop=True)
    h = bars.high.astype(float).reset_index(drop=True)
    low = bars.low.astype(float).reset_index(drop=True)
    ma = {f"ma{n}": factors.ma(c, n) for n in (5, 10, 20, 60)}
    mid = ma["ma20"]
    span = 2 * c.rolling(20, min_periods=20).std(ddof=0)
    groups = {
        "ma": (1, ma),
        "macd_12_26_9": (34, factors.macd(c)),
        "boll_20_2": (20, dict(mid=mid, upper=mid+span, lower=mid-span)),
        "kdj_9_3_3": (9, factors.kdj(c, h, low)),
    }
    def point(values, i):
        x = float(values.iloc[i])
        return round(x, 4) if math.isfinite(x) else None

    out = []
    for i in range(max(len(c)-limit, 0), len(c)):
        row = bars.iloc[i]
        nums = {k:float(row[k]) for k in (*daily.OHLC, "vol", "amount") if k in bars}
        _require(all(math.isfinite(x) for x in nums.values()))
        ind = {key: ({k:point(values[k], i) for k in values} if i+1 >= n else None)
               for key,(n,values) in groups.items()}
        out.append(dict(end=ends[i], **nums, indicators=ind))
    return out


def movement(bars):
    """Signed displacement / total path. No forward labels or trade instructions."""
    if len(bars) < 21:
        return dict(available=False, reason="少于21根完整K线")
    closes = bars.close.iloc[-21:].astype(float)
    path = closes.diff().abs().sum()
    last = float(closes.iloc[-1])
    prior = bars.iloc[-21:-1]
    volume = float(prior.vol.mean())
    prev_ma = float(closes.iloc[:-1].mean())
    current_ma = float(closes.iloc[1:].mean())
    held = float(bars.low.iloc[-1]) <= current_ma <= last
    return dict(available=True, intervals=20,
                signed_efficiency=round((last-float(closes.iloc[0]))/path, 5) if path else None,
                volume_vs_prior20=round(float(bars.vol.iloc[-1])/volume, 4) if volume else None,
                prior_high=float(prior.high.max()), prior_low=float(prior.low.min()),
                touch_rising_ma20=bool(current_ma>prev_ma and closes.iloc[-2]>prev_ma and held),
                note="净位移除以逐根收盘变动绝对值之和。平路径无定义。回踩为前收在均线上且本期触及上行MA20并收回，不能确认盘中顺序。")


def calendar(cache, now, historical_end=None):
    _require(now.utcoffset() is not None and not cache.is_symlink())
    local = now.astimezone(SHANGHAI)
    if historical_end is None:
        is_open, end = cached_session(cache, local)
        _require(is_open is not None and end is not None)
    else:
        # Only internal historical validation can opt into an older partition.
        end = historical_end
        _require(type(end) is str and len(end)==8 and end.isascii() and end.isdigit())
    _require(end+"150000" <= local.strftime("%Y%m%d%H%M%S"))
    if historical_end is None:
        return _calendar(cache, end)
    # A replay may have a covering exchange calendar instead of the exact key.
    # Only calendar labels through the cut-off are used, never later observations.
    anchor = datetime.strptime(end, "%Y%m%d")
    for offset in range(22):
        last = anchor + timedelta(days=offset)
        if last.date() > local.date():
            break
        path = cache/"tushare_trade_cal"/f"{last-timedelta(days=530):%Y%m%d}_{last:%Y%m%d}.parquet"
        if path.exists():
            dates, versions = _calendar(cache, last.strftime("%Y%m%d"))
            _require(end in dates)
            return [d for d in dates if d<=end], versions
    raise ValueError("Historical exchange calendar unavailable")


def checked_calendar(paths):
    _require(all(_version(p, 2<<20)==stamp for p,stamp in paths.items()))


def period_series(frame, following, limit):
    """One verified daily frame, one cutoff for all three horizons."""
    used = frame.trade_date.tolist()
    _require(used and used==sorted(set(used)) and (not following or following>used[-1]))
    result = {}
    for freq, rule in daily.FREQUENCIES.items():
        bars, finished = daily._closed_periods(frame, rule, used[-1], following)
        labels = [used[bisect_right(used, label)-1] for label in bars.trade_date]
        result[freq] = dict(count=len(bars), excluded_last_partial=not finished,
                            history=series(bars, labels, limit) if labels else [],
                            movement=movement(bars), missing_bars=max(0, limit-len(bars)))
    return result


def alignment(periods):
    """Compare the same closed-bar predicate. A missing monthly MA cannot vote."""
    evidence = {}
    for freq in daily.FREQUENCIES:
        rows = periods[freq]["history"]
        if not rows:
            continue
        last = rows[-1]
        ma = last["indicators"]["ma"]["ma20"]
        if ma is None or ma<=0:
            continue
        dist = 100*(last["close"]/ma-1)
        evidence[freq] = dict(end=last["end"],distance_pct=round(dist,3),
                              side="above" if dist>0 else "below" if dist<0 else "flat")
    sides = {r["side"] for r in evidence.values()}
    return dict(evidence=evidence,missing=[k for k in daily.FREQUENCIES if k not in evidence],
                conflict={"above","below"} <= sides,
                all_above=len(evidence)==3 and sides=={"above"},
                all_below=len(evidence)==3 and sides=={"below"},
                note="仅比较各自闭合周期的收盘相对 MA20，不替代动量或成交确认。")


def daily_series(cache, code, now, *, adjustment="none", limit=60, historical_end=None,
                 lookback=530):
    _require(adjustment in ("none","qfq") and symbols_for([code],set()) == [code]
             and type(limit) is int and 1<=limit<=120)
    dates, files = calendar(cache, now, historical_end)
    _require(type(lookback) is int and 22<=lookback<=530)
    dates = dates[-lookback:]
    end = dates[-1]
    following = _next_open(cache, end, files)
    reader = _Partitions(cache, code, now)
    rows = list(reader.daily_suffix(dates))
    _require(len(rows) >= 2)
    frame = daily._validated_daily(pd.DataFrame(rows[::-1]))
    used = dates[-len(frame):]
    _require(used == frame.trade_date.tolist())
    extra = None
    if adjustment == "qfq":
        # The two readers have separate byte/count ceilings but one time budget.
        extra = _Partitions(cache, code, now)
        extra.deadline = reader.deadline
        adj = [extra.one("tushare_adj_factor", d, ["adj_factor"]) for d in used]
        frame = daily._validated_daily(daily._qfq_or_error(frame,pd.DataFrame(adj)))
    result = period_series(frame,following,limit)
    levels = build_key_levels(frame) if extra else None
    reader.check()
    if extra:
        extra.check()
    checked_calendar(files)
    sources = list(reader.paths.values()) + (list(extra.paths.values()) if extra else [])
    return dict(data_kind="REAL_LOCAL_CACHE", live=False, historical=historical_end is not None,
                symbol=code, trade_date=end, checked_at=now.isoformat(),
                updated_at=datetime.fromtimestamp(max(s[3] for s in sources)/1e9,SHANGHAI).isoformat(),
                adjustment=adjustment, anchor=end if extra else None, levels=levels,
                source="Tushare daily" + (" + adj_factor" if extra else ""),
                units=dict(price="CNY/share",vol="手"), first_day=used[0], sessions=len(used),
                requested=lookback, expected=len(dates), coverage=len(used)/len(dates), periods=result,
                alignment=alignment(result),
                note="仅连续后缀。周月去首残段，未闭合末段不计。指标预热不足为 null。前复权仅用于截至锚点的复盘。")
