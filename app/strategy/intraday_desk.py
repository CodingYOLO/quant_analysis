"""Personal web view only. Pure L1 price diagnostics plus read-only prior-close levels.

No provider calls, no subscriptions, no writing to the watch cache. Never attach
this projection to MCP, the public board, replay, or notification channels.
"""
from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from heapq import nsmallest
import json
from math import ceil

from app.strategy import theme_focus as focus
from mcp_server.closed_research import _version
from mcp_server.p0_preview import SHANGHAI
from mcp_server.theme_contract import CODE


def scope(watch):
    return tuple(sorted({r["ts_code"] for r in watch or () if isinstance(r, dict)
                         and isinstance(r.get("ts_code"), str) and len(r["ts_code"]) == 9 and CODE.fullmatch(r["ts_code"])}))


def levels_version(root, day):
    path = root / "watch_levels_detail" / f"{day}__stable.json"
    try:
        return path, _version(path, 2 << 20)
    except (ValueError, OSError):
        return None


def levels_at(version, day, now):
    if not version:
        return {}
    path, token = version
    try:
        written = datetime.fromtimestamp(token[3] / 1e9, SHANGHAI)
        if written > now or written.strftime("%Y%m%d%H%M") < day + "1500":
            return {}
        with path.open("rb") as src:
            content = src.read((2 << 20) + 1)
        if len(content) != token[2] or _version(path, 2 << 20) != token:
            return {}
        rows = json.loads(content)
        return rows if isinstance(rows, dict) else {}
    except (OSError, ValueError, OverflowError, RecursionError):
        return {}


def prior_version(root, day):
    folder = root / "tail_archive"
    try:
        return (_version(folder / f"tail_{day}.parquet", 8 << 20),
                _version(folder / f"board_{day}.json", 1 << 20))
    except (ValueError, OSError):
        return None


@lru_cache(maxsize=2)
def _prior_pool(root, day, tokens):
    """Freeze the prior close selection before looking up any of today's quotes."""
    import pyarrow.parquet as pq
    from mcp_server.close_breadth import read_close
    end = datetime.strptime(day, "%Y%m%d").replace(tzinfo=SHANGHAI, hour=23, minute=59, second=59)
    with pq.ParquetFile(root / "tail_archive" / f"tail_{day}.parquet") as pf:
        meta = pf.metadata
        if not (1000 <= meta.num_rows <= 20000 and meta.num_row_groups <= 128
                and sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups)) <= 32 << 20):
            return None
        close = read_close(root, now=end)
        rows = pf.read(columns=["ts_code","name","close","base_at","tail_ret","amount"],
                       use_threads=False).to_pylist()
    if tokens != prior_version(root, day) or len(rows) != close["total"]:
        return None
    times = {r["base_at"] for r in rows if r["tail_ret"] is not None}
    if len(times) != 1:
        return None
    at = datetime.strptime(times.pop(), "%H:%M:%S").strftime("%H:%M:%S")
    if not "14:25:00" <= at < "14:45:00":
        return None
    valid = [r for r in rows if CODE.fullmatch(r["ts_code"]) and positive(r["amount"])
             and focus.label(r["name"]) and "ST" not in r["name"].upper() and "退" not in r["name"]
             and focus.finite(r["tail_ret"]) and -100 < r["tail_ret"] <= 100]
    if len(valid) < .7 * len(rows):
        return None
    ranked = sorted((r for r in valid if r["tail_ret"] > 0), key=lambda r:(-r["tail_ret"], r["ts_code"]))
    return dict(day=day, start=at, end=close["as_of"], n=len(valid), total=len(rows),
                positives=len(ranked), rows=[dict(code=r["ts_code"], name=r["name"],
                base=r["close"], tail_pct=r["tail_ret"]) for r in ranked[:12]])


def follow_prior(root, day, tokens, prices, stamp):
    if not tokens:
        return None
    try:
        pool = _prior_pool(root, day, tokens)
        if not pool or tokens != prior_version(root, day):
            return None
        rows = []
        for item in pool["rows"]:
            q = prices.get(item["code"])
            if not q or not 0 <= stamp-q["ts"] <= 15:
                rows.append(dict(item, state="无新报价"))
            elif abs(q["prev_close"] - item["base"]) >= .0001:
                rows.append(dict(item, state="昨收不符"))
            else:
                gain = q["pct_chg"]
                state = ("继续上行" if gain > 0 else "持平" if gain == 0 else
                         "已回吐" if (1+item["tail_pct"]/100)*(1+gain/100) <= 1 else "部分回吐")
                rows.append(dict(item, state=state, price=q["price"], pct=gain, ts=q["ts"]))
        return dict(pool, rows=rows)
    except (ValueError, TypeError, KeyError, OverflowError, OSError, RecursionError):
        return None


def positive(x):
    return focus.finite(x) and x > 0


def _spread(q):
    bid, ask = q.get("bid_px"), q.get("ask_px")
    if not all(isinstance(side, (tuple, list)) and side and positive(side[0])
               for side in (bid, ask)) or ask[0] <= bid[0]:
        return None
    return round(20000 * (ask[0] - bid[0]) / (ask[0] + bid[0]), 2)


def _overlay(code, q, f, sector, levels, windows):
    price, prev, pct = q["price"], q["prev_close"], q["pct_chg"]
    aligned = positive(f.get("close")) and abs(f["close"] - prev) < .0001
    ma = f.get("ma20") if aligned and positive(f.get("ma20")) else None
    rps = f.get("rps120") if aligned else None
    if not focus.finite(rps) or not 0 <= rps <= 100:
        rps = None
    if (not isinstance(levels, dict) or not positive(levels.get("eod_close"))
            or abs(levels["eod_close"] - prev) >= .0001):
        levels = {}
    support, resist = levels.get("sup_price"), levels.get("res_price")
    if not positive(support) or support > prev:
        support = None
    if not positive(resist) or resist < prev:
        resist = None
    low = q.get("low")
    if not positive(low) or low > price:
        low = None
    changes = {str(m): round(pct-old[code], 3) for m, (_,old) in windows.items()
               if focus.finite(old.get(code))}
    rel = round(pct - sector["avg"], 3) if sector else None
    vr = q.get("vol_ratio")
    # Neither this ratio nor yesterday's volume can establish pullback volume.
    return dict(code=code, price=price, pct=pct, ts=q["ts"], ma=ma, rps=rps, low=low,
                sector=f.get("industry"), relative=rel, moves=changes,
                support=support, resistance=resist, spread_bp=_spread(q), volume=q["vol"],
                vr=vr if positive(vr) else None)


def _condition(row):
    """The reference is fixed before the session. Daily extrema carry no touch time."""
    p, ma, lo = row["price"], row["ma"], row["low"]
    if row["support"] and p < row["support"]:
        return "失守前支撑"
    if ma and p < ma:
        return "跌破昨 MA20"
    if row["resistance"] and p >= row["resistance"]:
        return "到达前压力"
    if ma and lo and lo <= ma <= p:
        return "日内触线收回" if p > ma else "正在触线"
    if ma and 0 <= p / ma - 1 <= .01:
        return "接近昨 MA20"
    if row["support"] and p <= 1.01 * row["support"]:
        return "接近前支撑"
    if row["resistance"] and p >= .99 * row["resistance"]:
        return "接近前压力"
    return "观察" if ma or row["support"] or row["resistance"] else "缺前收参考"


def _quote_ages(prices, factors, selected, stamp):
    """Same valid L1 cohort as breadth, measured at sample time. No stale prices in signals."""
    bands = ([], [])
    personal = {}
    for code, q in prices.items():
        age = stamp - q["ts"]
        if age > 15:
            bands[int(age > 60)].append((q["ts"], code))
            if code in selected:
                personal[code] = ceil(age)
    # Bound the response even if the feed stalls. Personal exceptions are never truncated.
    delayed = []
    for band in reversed(bands):
        for ts, code in nsmallest(50, band):
            name = prices[code].get("name") or factors.get(code, {}).get("name")
            delayed.append(dict(code=code, name=name if focus.label(name) else "", seconds=ceil(stamp-ts)))
    slow, old = map(len, bands)
    return dict(fresh=len(prices)-slow-old, slow=slow, old=old, delayed=delayed, personal=personal)


def project(prices, factors, windows, board, codes, levels, stamp):
    """Use the same timestamp, factor partition and industry denominator as the heatmap."""
    sectors = {s["name"]: s for s in board["sectors"]}
    selected, tests = set(codes), []
    watch = {}
    recent = aligned = 0
    for code, q in prices.items():
        if not isinstance(code, str) or not CODE.fullmatch(code) or not 0 <= stamp-q["ts"] <= 15:
            continue
        recent += 1
        f = factors.get(code, {})
        if positive(f.get("close")) and abs(f["close"] - q["prev_close"]) < .0001:
            aligned += 1
        sector = sectors.get(f.get("industry"))
        if code in selected:
            row = _overlay(code, q, f, sector, levels.get(code), windows)
            watch[code] = dict(row, state=_condition(row))
        # Apply the existing theme retest rules to the full eligible stock universe.
        if f.get("ma20_up") is not True or not positive(f.get("ma20")):
            continue
        if q["price"] > f["ma20"] * 1.03 or q["price"] <= f["ma20"]:
            continue
        match = focus.shortlist([code], prices, factors)["retests"]
        if not match:
            continue
        row = _overlay(code, q, f, sector, {}, windows)
        row.pop("volume")
        row.update(name=match[0]["name"], state=_condition(row))
        tests.append(row)
    tests.sort(key=lambda x: (-x["rps"], x["code"]))
    return dict(watch=watch, candidates=tests[:12], total=len(tests),
                recent=recent, aligned=aligned, quote_ages=_quote_ages(prices, factors, selected, stamp))
