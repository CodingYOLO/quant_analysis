"""Personal desk only. Optional evidence from the current board and prior close.

No writes, provider calls, minute database, notifications or trading actions.
The peer test excludes the selected instrument from both sides of each comparison.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from functools import lru_cache
from math import fsum

from app.strategy import theme_focus as focus
from mcp_server.closed_research import _version
from mcp_server.p0_preview import SHANGHAI

_CHIP = ("cost_15pct", "cost_50pct", "cost_85pct", "cost_95pct", "winner_rate")
_HIGH = ("high20", "high60")
_LIMIT = {"high": 32 << 20, "chip": 4 << 20}
_STRONG = {"加速", "再走强", "扩散", "初步异动"}


def versions(root, day):
    out = []
    for kind, path in (("high", root/"factor_table"/(day+"_v45.parquet")),
                       ("chip", root/"tushare_cyq_perf_all"/(day+".parquet"))):
        try:
            out.append((kind, path, _version(path, _LIMIT[kind])))
        except (ValueError, OSError):
            out.append((kind, path, None))
    return tuple(out)


@lru_cache(maxsize=4)
def _columns(kind, path, token, day):
    """At most one bounded column projection per version. Never retain the watch list."""
    import pyarrow.parquet as pq

    columns = (("close", *_HIGH) if kind == "high" else ("trade_date", *_CHIP))
    with pq.ParquetFile(path) as file:
        m = file.metadata
        if not (4000 <= m.num_rows <= 10000 and m.num_row_groups <= 128
                and sum(m.row_group(i).total_byte_size for i in range(m.num_row_groups)) <= 96 << 20):
            return {}
        if kind == "chip" and "weight_avg" in file.schema_arrow.names:
            columns = (*columns, "weight_avg")
        data = file.read(columns=["ts_code", *columns], use_threads=False).to_pydict()
    if _version(path, _LIMIT[kind]) != token:
        return {}
    if kind == "chip" and any(str(d) != day for d in data["trade_date"]):
        return {}
    codes = data["ts_code"]
    if len(codes) != len(set(codes)):
        return {}
    return {code: dict(zip(columns, row)) for code, row in
            zip(codes, zip(*(data[key] for key in columns)))}


def close_inputs(version, day, now):
    result = {"high": {}, "chip": {}}
    for kind, path, token in version:
        if not token:
            continue
        try:
            written = datetime.fromtimestamp(token[3]/1e9, SHANGHAI)
            if written > now or written.strftime("%Y%m%d%H%M") < day+"1500":
                continue
            if token == _version(path, _LIMIT[kind]):
                result[kind] = _columns(kind, path, token, day)
        except (KeyError, TypeError, ValueError, OSError, OverflowError):
            continue
    return result


def _positive(x):
    return focus.finite(x) and x > 0


def pressure(price, prior, levels, chip, resistance=None):
    """Keep levels, historical chip quantiles and current price on their own clocks."""
    if not _positive(price) or not _positive(prior):
        return None
    markers, costs = [], None
    if _positive(levels.get("close")) and abs(levels["close"] - prior) < .0001:
        for key in _HIGH:
            value = levels.get(key)
            if _positive(value) and value >= prior:
                markers.append((key, value))
    if _positive(resistance) and resistance >= prior:
        markers.append(("resistance", resistance))
    p15, p50, p85, p95, winner = (chip.get(k) for k in _CHIP)
    if (all(_positive(x) for x in (p15,p50,p85,p95)) and p15 <= p50 <= p85 <= p95
            and focus.finite(winner) and 0 <= winner <= 100):
        costs = dict(p15=p15, p50=p50, p85=p85, p95=p95, nonwinner=round(100-winner, 2))
        markers.extend([("P50",p50),("P85",p85),("P95",p95)])
        if _positive(chip.get("weight_avg")):
            markers.append(("average", chip["weight_avg"]))
    above = [(name, p) for name,p in markers if p >= price]
    nearest = min((p for _,p in above), default=None)
    return dict(markers=dict(markers), costs=costs, nearest=nearest,
                sources=[name for name,p in above if p == nearest],
                distance=round(100*(nearest/price-1), 3) if nearest is not None else None)


def _basket(members, prices, windows):
    """Sufficient statistics shared by all selected names in this basket."""
    codes = members.intersection(prices)
    if len(codes) <= focus.MIN_SAMPLE:
        return None
    current = {k: prices[k]["pct_chg"] for k in codes}
    top = sorted(current, key=current.get, reverse=True)[:4]
    total = fsum(current.values())
    up = sum(x > 0 for x in current.values())
    steps = {}
    for minute in (5,15):
        if minute not in windows:
            continue
        seconds, past = windows[minute]
        if not 60*minute <= seconds <= 60*minute+focus.MAX_GAP:
            continue
        matched = codes.intersection(past)
        if not matched or not all(focus.finite(past[c]) for c in matched):
            continue
        delta = fsum(current[c]-past[c] for c in matched)
        breadth = sum((current[c]>0)-(past[c]>0) for c in matched)
        steps[str(minute)] = seconds, past, matched, delta, breadth

    def excluding(code):
        n, mapped = len(codes)-1, len(members)-1
        if code not in codes or n < focus.MIN_COVERAGE*mapped:
            return None
        value = current[code]
        rest = fsum(current[c] for c in [k for k in top if k != code][:3])
        row = dict(n=n, mapped=mapped, up=up-(value>0), avg=round((total-value)/n,4),
                   rest=round((total-value-rest)/(n-3),4), windows={})
        for label,(span,past,matched,delta,breadth) in steps.items():
            count = len(matched)-(code in matched)
            if count < max(focus.MIN_SAMPLE, .90*n):
                continue
            d = value-past[code] if code in matched else 0
            b = (value>0)-(past[code]>0) if code in matched else 0
            row["windows"][label] = dict(n=count, seconds=span, change=round((delta-d)/count,4),
                                         breadth=round(100*(breadth-b)/count,3))
        row["stage"] = focus.stage(row)
        row["strong"] = (row["stage"] in _STRONG if "5" in row["windows"] else None)
        return row
    return excluding


def peers(targets, prices, factors, groups, windows):
    """Evaluate every eligible concept; report the denominator, strongest and weakest."""
    wanted = set(targets).intersection(prices)
    output = {code: dict(industry=None, mapped=0, qualified=0, checked=0, strong=0,
                         best=None, worst=None) for code in wanted}

    def order(row):
        m = row["windows"].get("5", {})
        return (row["strong"] is True, m.get("change", -999), row["rest"], row["name"])

    by_industry = defaultdict(set)
    for code, f in factors.items():
        if f.get("industry"):
            by_industry[f["industry"]].add(code)
    for category, baskets in (("industry", by_industry), ("theme", groups)):
        for name, members in baskets.items():
            within = wanted.intersection(members)
            if not within:
                continue
            calc = _basket(members if isinstance(members, set) else set(members), prices, windows)
            for code in within:
                entry = output[code]
                if category == "theme":
                    entry["mapped"] += 1
                row = calc(code) if calc else None
                if not row:
                    continue
                row["name"] = name
                if category == "industry":
                    entry["industry"] = row
                    continue
                # Keep only two extrema per name, even with many overlapping mappings.
                # Unknown changes can illustrate coverage but never displace a matched row.
                entry["qualified"] += 1
                if row["strong"] is not None:
                    if not entry["checked"]:
                        entry["best"] = entry["worst"] = None
                    entry["checked"] += 1
                    entry["strong"] += int(row["strong"])
                elif entry["checked"]:
                    continue
                best = entry["best"]
                if best is None:
                    entry["best"] = row
                    continue
                worst = entry["worst"] or best
                entry["best"] = max(best, row, key=order)
                entry["worst"] = min(worst, row, key=order)
    return output


def background(f, price):
    """Daily direction is fixed at the previous close; today's price is an independent veto."""
    close, fast, slow = (f.get(key) for key in ("close", "ma20", "ma60"))
    rising = f.get("ma20_up")
    if not all(_positive(x) for x in (close, fast, slow, price)) or type(rising) is not bool:
        return None
    return dict(ma20=fast, ma60=slow, rising=rising, above=close > fast,
                holds=price > fast, supportive=close > fast >= slow and rising and price > fast)


def _closed(watch, code, minutes, stamp):
    """Accept only the most recent fully closed slot of this half-session, on the quote scale."""
    now = datetime.fromtimestamp(stamp, SHANGHAI)
    start = now.replace(hour=9 if now.hour < 12 else 13, minute=30 if now.hour < 12 else 0,
                        second=0, microsecond=0).timestamp()
    slot = 60*minutes
    if not slot <= stamp-start <= 7200:
        return None
    w = watch.source
    s = w.state
    if (w.broken or not s.count or w.last_clock > stamp or s.basis[:3] != (code, minutes, "raw")
            or w.last_end != s.ends[s.count-1] or watch.book.count != s.count
            or w.last_end != start + ((stamp-start)//slot)*slot):
        return None
    return s


def _structure(watch, s, price):
    """Use only actual active observations. Avoid relabelling a historical signal with today's peers."""
    j = s.count-1
    choices = [o for o in watch.book.active.values() if o.label in ("二买", "三买", "二卖", "三卖")
               and o.state in ("已锁定", "形成中") and o.visible <= o.observed <= s.ends[j]]
    signal = max(choices, key=lambda o: (o.observed, o.side), default=None)
    out = dict(end=s.ends[j], direction=None, signal=None, counter=None)
    if j and s.ends[j]-s.ends[j-1] == 1800:
        hi, lo = s.highs[j]-s.highs[j-1], s.lows[j]-s.lows[j-1]
        out["direction"] = 1 if min(hi, lo) > 0 else -1 if max(hi, lo) < 0 else 0
    def describe(o):
        fresh = any(n.key == o.key and n.observed == o.observed and n.received is not None
                    and 0 <= n.received-o.observed <= 15 for n in watch.last_changes)
        return dict(label=o.label, state=o.state, guard=o.guard, at=o.at, visible=o.visible,
                    observed=o.observed, intact=(price-o.guard)*o.side > 0, side=o.side,
                    contemporaneous=fresh)

    if signal:
        out["signal"] = describe(signal)
        # The same closed bar can lock a buy while initiating a sell hypothesis.
        contrary = [o for o in choices if o.side != signal.side]
        if contrary:
            out["counter"] = describe(max(contrary, key=lambda o: o.observed))
    return out


def _turn(s, price):
    from app.strategy.desk_chan_quality import evidence

    j = s.count-1
    # Do not search back until a favourable example appears. Use the latest tied low.
    if j < 5 or s.ends[j]-s.ends[j-5] != 1500:
        return dict(end=s.ends[j], status="同半场不足六根", confirmed=None)
    i = min(range(j-5, j+1), key=lambda k: (s.lows[k], -k))
    out = dict(end=s.ends[j], low=s.lows[i], at=s.ends[i], confirmed=False)
    if i == j or price <= s.lows[i]:
        return dict(out, status="仍在试低")
    if j-i < 2 or i < 3 or s.ends[i]-s.ends[i-3] != 900:
        return dict(out, status="低点前后路径不足", confirmed=None)
    q = evidence(s, s.ends[i], s.ends[j], 1)
    held = price > s.highs[i]
    return dict(out, pivot_ratio=q.pivot_volume_ratio, recovery_ratio=q.current_volume_ratio,
                barrier=s.highs[i], status=q.assessment if held else "未守住低点K线高点",
                confirmed=held and q.assessment == "缩量后转向获量能支持")


def alignment(code, price, stamp, streams=None):
    """Optional, caller-supplied validated monitors. No subscriptions and no L1 synthesis."""
    result = {"structure": None, "turn": None, "compatible": None}
    valid = {}
    for minutes, key in ((30, "structure"), (5, "turn")):
        watch = (streams or {}).get(minutes)
        if not watch:
            continue
        try:
            s = _closed(watch, code, minutes, stamp)
            if s is not None:
                result[key] = _structure(watch, s, price) if minutes == 30 else _turn(s, price)
                valid[minutes] = s
        except (AttributeError, KeyError, IndexError, TypeError, ValueError, ArithmeticError):
            continue
    if len(valid) == 2:
        half, short = valid[30], valid[5]
        end = half.ends[half.count-1]
        k = short.count-1-(short.ends[short.count-1]-end)//300
        result["compatible"] = (half.basis[2:] == short.basis[2:] and 0 <= k < short.count
                                and short.ends[k] == end and abs(short.closes[k]-half.closes[-1]) < .0001)
    return result


def enrich(view, prices, factors, groups, windows, day, now, version, *, streams=None):
    """Enrich existing personal rows only. Never return constituents, individual prints or raw files."""
    rows = [*view["watch"].values(), *view["candidates"]]
    if not rows:
        return
    stamp = now.timestamp()
    fresh = {c: q for c,q in prices.items() if 0 <= stamp-q["ts"] <= 15}
    targets = {r["code"] for r in rows}.intersection(fresh)
    # Old endpoints must have passed the same age check. Older scanner frames without
    # this metadata can still feed the original widget, but not the new strength test.
    history = {m: (span, {c: v for c,v in old.items() if c not in old.stale})
               for m,(span,old) in windows.items() if m in (5,15) and hasattr(old, "stale")}
    comparisons = peers(targets, fresh, factors, groups, history)
    files = close_inputs(version, day, now) if day and factors else {"high": {}, "chip": {}}
    for r in rows:
        code = r["code"]
        if code not in targets:
            continue
        q, f = fresh[code], factors.get(code, {})
        prev, price = q["prev_close"], q["price"]
        data = dict(peers=comparisons.get(code), day=None, daily=None, pressure=None,
                    periods=alignment(code, price, stamp, (streams or {}).get(code)))
        periods = data["periods"]
        for field in ("structure", "turn"):
            if periods[field] and periods[field]["end"] > q["ts"]:
                periods[field] = periods["compatible"] = None
        if periods["structure"]:
            for field in ("signal", "counter"):
                signal = periods["structure"][field]
                if signal:
                    # A later view must not backfill peers at the original signal time.
                    signal["contemporaneous"] &= 0 <= stamp-signal["observed"] <= 15
        if day and _positive(f.get("close")) and abs(f["close"]-prev) < .0001:
            data["day"] = day
            data["daily"] = background(f, price)
            data["pressure"] = pressure(price, prev, files["high"].get(code, {}),
                                        files["chip"].get(code, {}), r.get("resistance"))
        r["evidence"] = data
