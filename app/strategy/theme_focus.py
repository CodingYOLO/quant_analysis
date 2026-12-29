"""同帧题材分析。纯计算，既不调用供应商也不使用资金估算。"""
from __future__ import annotations

import math
from statistics import median

from mcp_server.theme_contract import CODE, label

MIN_SAMPLE = 5
MIN_COVERAGE = .70
PERIODS = (5, 15, 30)
MAX_GAP = 50  # scanner cadence 30 seconds; a missed scan invalidates the window


def finite(v):
    return type(v) in (int, float) and math.isfinite(v)


def price_sample(rows, now, phase_start):
    """Already origin-filtered L1 only. A previous session's last print is not a PM tick."""
    prices = {}
    for r in rows:
        code = r.get("ts_code")
        if not code or r.get("suspended") or any(not finite(r.get(k)) or r[k] <= 0
                                                 for k in ("vol", "price", "prev_close", "ts")):
            continue
        # Reserve the existing 5s read deadline within the shared 300s tick lifetime.
        if not max(now - 295, phase_start) <= r["ts"] <= now or not finite(r.get("pct_chg")):
            continue
        if abs((r["price"] / r["prev_close"] - 1) * 100 - r["pct_chg"]) > .011:
            continue
        if code in prices:
            raise ValueError("duplicate security")
        prices[code] = r
    return prices


def _avg(v):
    return math.fsum(v) / len(v)


def rank_themes(prices, groups, factors, industry=""):
    """Compare to a basket of industry means weighted like the concept's valid members."""
    by_industry = {}
    for code, q in prices.items():
        sector = factors.get(code, {}).get("industry")
        if sector:
            by_industry.setdefault(sector, []).append(q["pct_chg"])
    means = {k: _avg(v) for k, v in by_industry.items() if len(v) >= MIN_SAMPLE}
    allowed = {c for c,f in factors.items() if f.get("industry")==industry} if industry else None
    eligible = prices.keys() if allowed is None else allowed.intersection(prices)
    if len(eligible) < MIN_SAMPLE:
        return []
    caps = {}
    for c in eligible:
        q = prices[c]
        cap = q.get("limit_up")
        if finite(cap) and cap > q["prev_close"] and q["price"] <= cap + .0001:
            caps[c] = q["pct_chg"] > 0 and abs(q["price"] - cap) <= .0001
    references = {c: means.get(factors.get(c, {}).get("industry")) for c in eligible}
    ranked = []
    for theme, members in groups.items():
        mapped = members if isinstance(members, (set, frozenset)) else set(members)
        if allowed is not None:
            mapped = mapped & allowed
        codes = mapped & eligible
        n = len(codes)
        if n < MIN_SAMPLE or n < MIN_COVERAGE * len(mapped):
            continue
        pct = sorted(prices[c]["pct_chg"] for c in codes)
        paired = [c for c in codes if references[c] is not None]
        refs = [references[c] for c in paired]
        verified = codes & caps.keys()
        limit_n, limits = len(verified), sum(caps[c] for c in verified)
        avg, mid, rest = _avg(pct), median(pct), _avg(pct[:-3])
        comparable = len(refs) >= max(MIN_SAMPLE, MIN_COVERAGE * n)
        ref = _avg(refs) if comparable else None
        paired_avg = _avg([prices[c]["pct_chg"] for c in paired]) if comparable else None
        ranked.append(dict(theme=theme, mapped=len(mapped), n=n, up=sum(x > 0 for x in pct),
                           hot=sum(x >= 5 for x in pct), limit_n=limit_n, limits=limits if limit_n else None,
                           avg=round(avg, 4), median=round(mid, 4), rest=round(rest, 4),
                           ref_n=len(paired), ref=round(ref, 4) if comparable else None,
                           paired_avg=round(paired_avg, 4) if comparable else None,
                           excess=round(paired_avg-ref, 4) if comparable else None,
                           _codes=codes, _avg=avg, _strength=min(mid, rest)))
    # Retain the independent, uncollapsed gain rank even when the robust ranking differs.
    for i, row in enumerate(sorted(ranked, key=lambda x: (-x["_avg"], x["theme"])), 1):
        row["gain_rank"] = i
    ranked.sort(key=lambda x: (-x["_strength"], -x["hot"]/x["n"], -x["_avg"], x["theme"]))
    for i, row in enumerate(ranked, 1):
        row["rank"] = i
    return ranked


def distinct(rows, limit):
    """Group near duplicates, never discard a subset just for being inside a broad theme."""
    shown = []
    for row in rows:
        a = row["_codes"]
        for prev in shown:
            b = prev["_codes"]
            common = len(a & b)
            # Near-identical labels can still diverge. Keep both if the trimmed
            # strength gap is material (one percentage point).
            if (common >= .65 * (len(a) + len(b) - common)
                    and abs(prev["_strength"] - row["_strength"]) < 1):
                if len(prev["related"]) < 3:
                    prev["related"].append(row["theme"])
                break
        else:
            if len(shown) < limit:
                shown.append(dict(row, related=[]))
    return shown


def intervals(history, now, key):
    """Oldest endpoint at or before target, at most one scan early. Never shorten a window."""
    out = {}
    end = now
    for stamp, version, values in reversed(history):
        if version != key or stamp > end or end - stamp > MAX_GAP:
            break
        end = stamp
        for m in PERIODS:
            age = now - stamp
            if m * 60 <= age <= m * 60 + MAX_GAP and m not in out:
                out[m] = (round(age, 2), values)
        if 30 in out:
            break
    return out


def _strength(changes):
    return min(median(changes), _avg(sorted(changes)[:-3]))


def movement(codes, prices, windows):
    # Each delta uses the same securities on both ends. Missing coverage never means zero.
    result = {}
    for minutes in PERIODS:
        if minutes not in windows:
            continue
        age, past = windows[minutes]
        both = codes.intersection(past)
        if len(both) < max(MIN_SAMPLE, .90 * len(codes)):
            continue
        now = [prices[c]["pct_chg"] for c in both]
        old = [past[c] for c in both]
        result[str(minutes)] = dict(seconds=age, n=len(both), change=round(_avg(now)-_avg(old), 4),
                                    strength=round(_strength(now) - _strength(old), 4),
                                    breadth=round(100 * (sum(v > 0 for v in now) -
                                                         sum(v > 0 for v in old)) / len(both), 3))
    return result


def stage(row):
    """Heuristic descriptions of price breadth, never labelled as order flow."""
    steps = row["windows"]
    if "5" not in steps:
        return "待积累"
    d, b = steps["5"]["change"], steps["5"]["breadth"]
    up = row["up"] / row["n"]
    if d <= -.5 and (b <= -5 or up < .5):
        return "回落"
    if row["avg"] > 0 and (row["rest"] <= 0 or b <= -5 or d <= -.5):
        return "分歧"
    if d >= .3 and b >= 0 and up >= .6 and row["rest"] > 0:
        # Compare non-overlapping 10m and 5m legs only with a full common universe.
        if "15" in steps and steps["15"]["n"] == steps["5"]["n"] == row["n"]:
            early = steps["15"]["change"] - d
            if round(early, 4) <= -.4:
                return "再走强"
            if early > 0 and d >= .6 and d / steps["5"]["seconds"] > early / (
                    steps["15"]["seconds"] - steps["5"]["seconds"]):
                return "加速"
        return "扩散" if b >= 5 else "初步异动"
    return "观察"


def shortlist(codes, prices, factors):
    """Per-theme detail, max five. No cost proxy, no synthetic intraday MA or volume ratio."""
    leaders, trend, tests = [], [], []
    for code in codes:
        r, f = prices[code], factors.get(code, {})
        if code.startswith("302"):
            continue
        name = f.get("name") or r.get("name")
        if not label(name) or not CODE.fullmatch(code) or "ST" in name.upper() or "退" in name:
            continue
        aligned = finite(f.get("close")) and abs(f["close"] - r["prev_close"]) < .0001
        ma, rps = f.get("ma20"), f.get("rps120")
        valid = aligned and finite(ma) and ma > 0 and finite(rps) and 0 <= rps <= 100
        stock = dict(code=code, name=name, price=r["price"], pct=r["pct_chg"], ts=r["ts"],
                     ma20=round(ma, 4) if valid else None, rps=round(rps, 2) if valid else None)
        if r["pct_chg"] > 0:
            leaders.append(stock)
        if (not valid or rps < 70 or f["close"] <= ma or r["price"] <= ma
                or f.get("ma20_up") is not True):
            continue
        trend.append(stock)
        low = r.get("low")
        if (finite(low) and .98 * ma <= low <= 1.01 * ma and low < r["price"] <= 1.03 * ma
                and r["price"] >= 1.005 * low):
            tests.append(dict(stock, low=low))
    best = sorted(leaders, key=lambda s: (-s["pct"], s["code"]))[:2]
    near = sorted(tests, key=lambda s: (-s["rps"], s["code"]))[:2]
    seen = {s["code"] for s in best+near}
    core = sorted((s for s in trend if s["code"] not in seen),
                  key=lambda s: (-s["rps"], -s["pct"], s["code"]))[:1]
    return dict(leaders=best, core=core, retests=near)


def display(row, prices, factors, windows, stocks):
    out = {k: v for k, v in row.items() if not k.startswith("_")}
    out.setdefault("related", [])
    out["windows"] = movement(row["_codes"], prices, windows)
    out["stage"] = stage(out)
    if stocks:
        out["stocks"] = shortlist(row["_codes"], prices, factors)
    return out
