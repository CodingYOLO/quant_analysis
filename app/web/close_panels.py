"""Read-only daily charts and same-basket breadth. No provider fallbacks or warmups."""
from __future__ import annotations

from datetime import datetime
from threading import BoundedSemaphore
import time

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from app.factors.core import ma
from app.strategy.market_sentiment import _INDICES, _CAP_LARGE, _CAP_MICRO, _lianban_dist
from app.web import sector_desk as sd
from mcp_server import v3_research as research
from mcp_server.closed_research import _require
from mcp_server.v33_diagnosis import bounded

BUSY = BoundedSemaphore(1)
PERIODS = (5, 20, 60)


def _archive(root, now, day, span):
    dates, versions = sd.calendar(root, now, day)
    _require(len(dates) >= span and dates[-1] == day)
    a = research.Archive(root, now, dates[-(span+60):])
    a.versions.update(versions)
    return a


def _daily(a, folder, day, fields, minimum=4000):
    path = a.root / folder / (day + ".parquet")
    a.watch(path, day, 4 << 20)
    t = bounded(path, ["ts_code", "trade_date", *fields], 16 << 20, minimum)
    _require(not t["ts_code"].null_count and not t["trade_date"].null_count and pc.all(pc.equal(t["trade_date"], day)).as_py()
             and pc.count_distinct(t["ts_code"]).as_py() == len(t))
    return t


def _grid(a, days, folder, fields):
    parts = []
    for day in reversed(days):
        t = sd._optional(_daily, a, folder, day, fields)
        if t is not None:
            parts.append(t)
    if not parts:
        return None
    frame = pa.concat_tables(parts).to_pandas(use_threads=False)
    frame = frame[frame.ts_code.str.fullmatch(sd.CODE)]
    _require(frame.ts_code.nunique() <= 12000)
    return frame.set_index(["trade_date", "ts_code"]).unstack().reindex(days)


def _values(x):
    return [None if not np.isfinite(n) else round(float(n), 3) for n in x]


def _price_panel(a, visible):
    panel = _grid(a, a.days, "tushare_daily", ["close", "pre_close", "pct_chg", "amount"])
    _require(panel is not None)
    close, prev, ret, amt = (panel[k].to_numpy(dtype=float) for k in ("close", "pre_close", "pct_chg", "amount"))
    with np.errstate(invalid="ignore", divide="ignore"):
        good = ((close >= .001) & (prev >= .001) & (amt >= .001) & (amt <= 1e12)
                & (np.abs(100*(close/prev-1)-ret) < .05) & (ret >= -100) & (ret <= 1e5))
    good[good.sum(axis=1) < 4000] = False
    c = np.where(good, close, np.nan)
    # Exact session windows. Missing rows break an MA, including on suspensions.
    flags = {}
    for n in PERIODS:
        avg = ma(pd.DataFrame(c), n).to_numpy()[-visible:]
        flags[n] = np.where(np.isfinite(avg), (c[-visible:] - avg) > 1e-9, np.nan)
    return (panel.close.columns, flags, np.where(good, ret, np.nan)[-visible:],
            np.where(good, amt, np.nan)[-visible:], c[-visible:])


def _limits(a, day):
    up = sd._optional(_daily, a, "tushare_limit_U", day, ["limit_times"], 1)
    down = sd._optional(_daily, a, "tushare_limit_D", day, [], 1)
    result = dict(lu=len(up) if up is not None else None, ld=len(down) if down is not None else None)
    if up is not None:
        data = up.to_pandas(use_threads=False)
        if data.limit_times.between(1, 100).all() and data.limit_times.mod(1).eq(0).all():
            ladder, height = _lianban_dist(data)
            result.update(height=height, b3=ladder.get(3, 0), b4=ladder.get(4, 0),
                          b5=sum(n for k, n in ladder.items() if k >= 5))
    return result


def _ratio(row):
    n = int(np.isfinite(row).sum())
    return [round(100 * float(np.nansum(row))/n, 2) if n else None, n]


def _series(a, count, tiers):
    columns, flags, returns, amounts, close = _price_panel(a, count)
    days = a.days[-count:]
    caps = _grid(a, days, "tushare_daily_basic", ["circ_mv", "close"]) if tiers else None
    if caps is not None:
        mv = caps.circ_mv.reindex(columns=columns).to_numpy()/10000
        match = np.abs(caps.close.reindex(columns=columns).to_numpy() - close) < .005
        mv = np.where(match & np.isfinite(mv) & (mv > 0), mv, np.nan)
    out = []
    for i, day in enumerate(days):
        r = returns[i]
        valid = int(np.isfinite(r).sum())
        row = dict(day=day, n=valid, **{f"m{n}": _ratio(flags[n][i]) for n in PERIODS})
        row.update(sd._optional(_limits, a, day, default={}))
        if valid:
            up = int((r > 0).sum())
            row.update(up=up, down=int((r < 0).sum()), rise=round(up*100/valid, 2),
                       median=round(float(np.nanmedian(r)), 2),
                       amount=round(float(np.nansum(amounts[i]))/100000, 2))
            if row["m5"][0] is not None:
                row["temp"] = round((row["rise"] + row["m5"][0])/2, 2)
            if caps is not None:
                v = mv[i]
                for k, mask in (("micro", v < _CAP_MICRO), ("large", v > _CAP_LARGE),
                                ("mid", (v >= _CAP_MICRO) & (v <= _CAP_LARGE))):
                    row[k] = _ratio(flags[5][i, mask])
        out.append(row)
    return out, columns, flags, returns, close


def _index(a, code, count):
    # Select a single vintage. Reindex before computing averages, never shift across a gap.
    end = a.day
    folder = a.root / "tushare_index_range"
    paths = sorted(folder.glob(f"{code}_????????_{end}.parquet"))[:2]
    paths.append(a.root / ("tushare_index_"+code) / (end+".parquet"))
    for path in paths:
        if not path.is_file():
            continue
        a.watch(path, end, 4 << 20)
        t = bounded(path, ["ts_code", "trade_date", "close", "pre_close"], 16 << 20, 1).to_pandas()
        _require(t.ts_code.eq(code).all() and t.trade_date.is_unique and t.trade_date.notna().all())
        t = t.set_index("trade_date").reindex(a.days)
        c = t.close.where(t.close.gt(0) & np.isfinite(t.close))
        p = t.pre_close.where(t.pre_close.gt(0) & np.isfinite(t.pre_close))
        _require(pd.notna(c.iloc[-1]) and not ((c.shift()-p).abs() > .011).any())
        base = p.iloc[-count]
        if len(c) > count and pd.notna(c.iloc[-count-1]):
            base = c.iloc[-count-1]
        result = dict(code=code, close=_values(c[-count:]), daily=_values(100*(c/p-1).iloc[-count:]),
                      cumulative=_values(100*(c.iloc[-count:]/base-1)),
                      ma20=_values(ma(c, 20).iloc[-count:]), ma60=_values(ma(c, 60).iloc[-count:]))
        for n in PERIODS:
            result[str(n)] = _values((100*(c/c.shift(n)-1)).iloc[-count:])
        return result


def panorama(root, end="", count=20, now=None):
    now = now or datetime.now(research.SHANGHAI)
    _require(count in (20, 60, 120))
    if not BUSY.acquire(blocking=False):
        return dict(ok=False, error="正在核对另一份收盘数据，请稍后再查。")
    try:
        latest = sd.cached_session(root, now)[1]
        day = end or latest
        _require(day and (not latest or day <= latest))
        a = _archive(root, now, day, count)
        rows, *_ = _series(a, count, True)
        _require(rows[-1]["n"] > 0)
        indices = {}
        for name, code in [*_INDICES, ("科创50", "000688.SH"), ("沪深300", "000300.SH")]:
            data = sd._optional(_index, a, code, count)
            if data:
                indices["中证全指" if name == "全A" else name] = data
        _require(time.monotonic() < a.deadline)
        _require(end or sd.cached_session(root, now)[1] == day)
        return dict(ok=True, day=day, rows=rows, indices=indices, updated=a.check(),
                    checked=now.isoformat(timespec="seconds"),
                    base=a.days[-count-1] if len(a.days) > count else None)
    finally:
        BUSY.release()


def _basket(indices, flags, ret, mapped):
    # Both dates in each comparison use the very same stocks, with a 90% coverage gate.
    need = max(5, int(np.ceil(mapped*.9)))
    result = {}
    for n in PERIODS:
        sub = flags[n][:, indices]
        value, count = _ratio(sub[-1])
        result[str(n)] = [value if count >= need else None, count]
        for lag in (1, 3, 5):
            pair = np.isfinite(sub[-1]) & np.isfinite(sub[-1-lag])
            if pair.sum() >= need:
                result[f"d{n}_{lag}"] = round(float((sub[-1, pair]-sub[-1-lag, pair]).mean())*100, 2)
                result[f"n{n}_{lag}"] = int(pair.sum())
    daily = ret[:, indices]
    for lag in (1, 3, 5, 20):
        x = daily[-lag:]
        valid = np.isfinite(x).all(axis=0)
        if valid.sum() >= need:
            changes = x[:, valid].mean(axis=1)
            result["r"+str(lag)] = round(float(np.prod(1+changes/100)-1)*100, 3)
            result["count"+str(lag)] = int(valid.sum())
            if lag == 20:
                track = np.cumprod(1+changes/100)
                if np.all(track > 0):
                    result["bias"] = round(float(track[-1]/track.mean()-1)*100, 3)
                    result["prev_bias"] = round(float(track[-2]/np.mean(np.r_[1., track[:-1]])-1)*100, 3)
    return result


def enrich(root, now, result, evidence):
    day = result["day"]
    a = _archive(root, now, day, 20)
    rows, columns, flags, ret, _ = _series(a, 20, False)
    _require(rows[-1]["n"] == result["market"]["n"] and rows[-1]["up"] == result["market"]["up"])
    at = {code:i for i, code in enumerate(columns)}
    extra = []
    for r in result["rows"]:
        if not r.get("pool"):
            continue
        members = evidence.get(r["kind"], {}).get(r["name"], set())
        ix = [at[c] for c in sorted(members) if c in at]
        if len(ix) >= 5 and min(r["matched"], r["reported"]) >= .9*max(r["matched"], r["reported"]):
            extra.append((r, _basket(ix, flags, ret, len(members))))
    _require(time.monotonic() < a.deadline)
    a.check()
    for r, stats in extra:
        r["compare"] = stats
    result["tape"] = rows


def _swing(a):
    """Twenty daily event windows. Calculate each signal before measuring its outcome."""
    days = a.days[-41:]
    _require(len(days) == 41)
    p = _grid(a, days, "tushare_daily", ["close","low","amount","pre_close","pct_chg"])
    f = _grid(a, days, "tushare_adj_factor", ["adj_factor"])
    _require(p is not None and f is not None)
    factor = f.adj_factor.reindex(columns=p.close.columns).to_numpy(dtype=float)
    c, low, amount, prev, pct = (p[k].to_numpy(dtype=float)
                                 for k in ("close","low","amount","pre_close","pct_chg"))
    with np.errstate(invalid="ignore", divide="ignore"):
        valid = ((low > 0) & (c >= low) & (c < 1e8) & (prev > 0) & (amount > 0) &
                 (amount <= 1e12) & (factor > 1e-10) & (factor < 1e10) &
                 (np.abs(100*(c/prev-1)-pct) < .05))
    valid[valid.sum(axis=1) < 4000] = False
    factor = np.where(valid, factor, np.nan)
    names = sd._optional(sd._names, a, default={})
    return _swing_windows(days, p.close.columns, names, c*factor, low*factor,
                          np.where(valid, amount, np.nan), factor)


def _swing_windows(days, codes, names, close, low, amount, adj):
    # The common divisor is the signal date's factor. Only divide for display.
    # Price comparisons within a window and ratios across dates cancel the divisor.
    fast = ma(pd.DataFrame(close), 5).to_numpy()
    slow = ma(pd.DataFrame(close), 20).to_numpy()
    money = ma(pd.DataFrame(amount), 5).to_numpy()
    current, prior = close[1:], close[:-1]
    base = np.lib.stride_tricks.sliding_window_view(low, 5, axis=0).min(axis=-1)
    floor = np.full_like(current, np.nan)
    floor[4:] = base[:-1]
    ratio = amount[1:]/money[:-1]
    enough = np.isfinite(slow[1:]) & np.isfinite(slow[:-1]) & np.isfinite(ratio)
    trend = (fast[1:] > slow[1:]+1e-9) & (slow[1:] > slow[:-1]+1e-9)
    reclaim = ((low[1:] <= fast[:-1]+1e-9) & (current > fast[:-1]+1e-9) &
               (current > fast[1:]+1e-9) & (current > prior+1e-9))
    broken = (current < slow[1:]-1e-9) & ((current < floor-1e-9) | (prior < slow[:-1]-1e-9))
    d = enough & trend & reclaim & (ratio >= 1)
    k = enough & broken & (ratio >= 1)
    # A new event needs a valid non-trigger on the preceding session.
    known = (enough[1:] & enough[:-1])[-20:]
    def first(mask):
        return known & (mask[1:] & ~mask[:-1])[-20:]
    fresh = {"D": first(d), "K": first(k)}
    full = np.lib.stride_tricks.sliding_window_view(close[-20:], 5, axis=0)
    after = np.where(np.isfinite(full).all(axis=-1), 100*(full[:,:,-1]/full[:,:,0]-1), np.nan)
    def results(events):
        changes = after[events[:-4]]
        usable = changes[np.isfinite(changes)]
        return dict(total=int(events.sum()), mature=len(usable),
                    pending=int(events[-4:].sum()), gaps=len(changes)-len(usable),
                    up=int((usable>1e-8).sum()), down=int((usable < -1e-8).sum()),
                    median=round(float(np.median(usable)), 3) if len(usable) else None)
    rows = []
    for i in np.flatnonzero(d[-1] | k[-1]):
        key = "D" if d[-1,i] else "K"
        a = adj[-1,i]
        new = bool(fresh[key][-1,i]) if known[-1,i] else None
        rows.append(dict(code=codes[i],name=names.get(codes[i]),state=key,new=new,
                         price=round(float(close[-1,i]/a), 4), ratio=round(float(ratio[-1,i]), 3),
                         amount=round(float(amount[-1,i])/1e5, 3),
                         levels=[round(float(v/a),4) for v in (fast[-2,i],fast[-1,i],slow[-2,i],slow[-1,i],
                                 low[-1,i],floor[-1,i],close[-2,i])]))
    rows.sort(key=lambda r: (-r["amount"], r["code"]))
    return dict(rows=rows, present=int(np.isfinite(close[-1]).sum()), eligible=int(enough[-1].sum()),
                start=days[-20], review={key:results(values) for key,values in {**fresh,"base":known}.items()})
