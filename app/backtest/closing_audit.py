"""Read-only, point-in-time study of the saved system stock_pool, never personal lists.

Use existing exchange sessions, the pool's actual strategy tags, scores and focus flag.
This measures paths after selection. It cannot reconstruct rejected names or sent mail.
No provider fallback, schema initialization, model, execution simulation or write path.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3
from statistics import fmean

import pandas as pd

from app.backtest.signal_eval import _agg
from app.strategy.closing_pool import Pending, digest, prior_test, read_pool
from app.strategy.stock_pool import STRATEGY_NAMES, infer_market_label
from mcp_server.closed_research import _version
from mcp_server.v3_research import Archive, BAD, SHANGHAI, fixed_table
from mcp_server.v3_series import calendar, checked_calendar

HORIZONS = (1, 3, 5)
FIELDS = ("open", "high", "low", "close", "vol", "pre_close", "pct_chg")
UNKNOWN = "缺档"
MAX_ROWS = 60000


def _stable_db(path):
    # SQLite immutable reads must not silently ignore outstanding journal pages.
    for suffix in ("-wal", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.is_symlink() or (sidecar.exists() and sidecar.stat().st_size):
            raise ValueError("系统池有未合并写入，本次停止")
    return _version(path, 2 << 30)


def _pool_rows(path, start, end):
    stamp = _stable_db(path)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""
            SELECT run_date, created_at, ts_code, strategies, is_focus, focus_score, close
            FROM stock_pool WHERE run_date BETWEEN ? AND ?
            ORDER BY run_date, focus_score DESC, ts_code LIMIT ?
        """, (start, end, MAX_ROWS + 1)).fetchall()
    if len(rows) > MAX_ROWS or _stable_db(path) != stamp:
        raise ValueError("系统池超出分析容量或读取时被改写")
    return rows, stamp


def _positive(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def _cohort(cache, day, versions, now):
    """Check the stored membership digest, not mail delivery or re-validation of inputs."""
    path = cache / "closing_pool" / (day + ".json")
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("异常选股批次路径")
    if not path.exists():
        versions[path] = None
        return "unbound"
    try:
        versions[path] = _version(path, 8192)
        meta = json.loads(path.read_text())
        built = datetime.fromisoformat(meta["built"])
        if built.utcoffset() is None:
            return "invalid"
        built = built.astimezone(SHANGHAI)
        if (meta["day"] != day or meta["version"] != 1 or built > now
                or built.strftime("%Y%m%d") != day or built.hour < 15):
            return "invalid"
        rows = read_pool(cache, day, immutable=True)
        if meta["rows"] == len(rows) and meta["pool"] == digest(rows):
            return "bound"
    except BAD + (Pending, sqlite3.Error):
        pass
    return "invalid"


def _signals(rows, days, now, excluded):
    """Validate before any outcomes are read. An unobserved session is not a zero-hit day."""
    sessions = set(days)
    keys = Counter((r["run_date"], r["ts_code"]) for r in rows)
    signals = defaultdict(list)
    for r in rows:
        day, code = r["run_date"], r["ts_code"]
        if day not in sessions or not code or keys[day, code] != 1:
            excluded["session_or_duplicate"] += 1
            continue
        try:
            created = datetime.strptime(r["created_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI)
            if created.strftime("%Y%m%d") != day or created.hour < 15 or created > now:
                raise ValueError
        except (ValueError, TypeError):
            excluded["outside_close"] += 1
            continue
        try:
            tags = json.loads(r["strategies"])
            if (not isinstance(tags, list) or not tags or not set(tags) <= STRATEGY_NAMES.keys()
                    or r["is_focus"] not in (0, 1) or not _positive(r["close"])
                    or not 0 <= r["focus_score"] <= 100):
                raise ValueError
        except (TypeError, ValueError):
            excluded["invalid_signal"] += 1
            continue
        signals[day].append((r, sorted(set(tags))))
    return signals


class _MarketInputs:
    """Only already validated frames. The website's existing regime rule reads counts."""
    def __init__(self, daily, limits):
        self.daily, self.limits = daily, limits

    def get_daily(self, day):
        return self.daily

    def get_limit_list(self, day, kind):
        return self.limits[kind]


def _load_day(root, day, now, codes, classify, versions, failures):
    archive = Archive(root, now, [day])
    regime = UNKNOWN
    try:
        prices = fixed_table(archive, "tushare_daily", day, FIELDS, 4000)
        prices = prices.set_index("ts_code")
        bars = prices[prices.index.isin(codes)].astype(float)
    except BAD:
        failures["daily"] += 1
        return {}, regime
    try:
        factors = fixed_table(archive, "tushare_adj_factor", day, ["adj_factor"], 4000)
        bars["adj_factor"] = pd.to_numeric(factors.set_index("ts_code").adj_factor, errors="coerce")
    except BAD:
        failures["factor"] += 1
        bars["adj_factor"] = float("nan")
    if classify:
        try:
            limits = {k: fixed_table(archive, f"tushare_limit_{k}", day, []) for k in "UDZ"}
            if prices.pct_chg.isna().any() or not prices.pct_chg.abs().lt(math.inf).all():
                raise ValueError
            regime = infer_market_label(day, _MarketInputs(prices, limits))
        except BAD:
            failures["regime"] += 1
    archive.check()
    versions.update(archive.versions)
    return dict(zip(bars.index, bars[[*FIELDS, "adj_factor"]].itertuples(index=False))), regime


def _path(window):
    """Next open to T+h close, including intermediate lows. No skip across a missing session."""
    if any(b is None or not all(_positive(x) for x in (b.open, b.close, b.low, b.high, b.vol, b.adj_factor))
           or not b.low <= min(b.close, b.open) <= max(b.close, b.open) <= b.high for b in window):
        return "gap", None
    if window[0].high == window[0].low:
        return "flat_entry", None
    entry = window[0].open * window[0].adj_factor
    peak, worst, drawdown = entry, 0., 0.
    for bar in window:
        close = bar.close * bar.adj_factor
        worst = min(worst, bar.low * bar.adj_factor / entry - 1)
        peak = max(peak, close)
        drawdown = min(drawdown, close / peak - 1)
    return "ok", (100 * (close / entry - 1), 100 * worst, 100 * drawdown)


def _summarize(items):
    result = _agg([r[1] for r in items])
    result["days"] = len({r[0] for r in items})
    result["mean_adverse"] = round(fmean(r[2] for r in items), 2) if items else None
    result["mean_close_drawdown"] = round(fmean(r[3] for r in items), 2) if items else None
    return result


def _paired(items, key, sessions, horizon):
    """Compare daily equally weighted cohorts with their disjoint same-day complement."""
    pairs = defaultdict(lambda: ([], []))
    for day, ret, _, _, groups in items:
        pairs[day][0 if key in groups else 1].append(ret)
    deltas = {day: fmean(a) - fmean(b) for day, (a, b) in pairs.items() if a and b}
    # Each offset is one calendar-spaced check. Do not select the most favourable offset.
    by_offset = [_agg([deltas[d] for d in sessions[i::horizon] if d in deltas])
                 for i in range(horizon)]
    return {**_agg(list(deltas.values())), "non_overlapping": by_offset}


def _breakdown(items, sessions, horizon):
    groups = defaultdict(list)
    for item in items:
        for key in item[4]:
            groups[key].append(item)
    names = sorted(set(groups) | set(STRATEGY_NAMES) | {"focus", "score75", "top10"})
    return {"all": _summarize(items),
            "groups": {key: _summarize(groups[key]) for key in names},
            "paired_points": {key: _paired(items, key, sessions, horizon)
                              for key in names if not key.startswith("市场/")},
            "market_strategy": {regime: {
                key: _summarize([r for r in subset if key in r[4]])
                for key in (*STRATEGY_NAMES, "focus", "score75", "top10", "缩量触线收回")
            } for regime, subset in groups.items() if regime.startswith("市场/")}}


def evaluate(days, signals, history, regimes, excluded):
    """Freeze labels and order on D. Only the path calculation sees D+1 onwards."""
    counts = {h: Counter() for h in HORIZONS}
    valid = {h: [] for h in HORIZONS}
    tags = Counter(dict.fromkeys(STRATEGY_NAMES, 0))
    tested = Counter()
    for i, day in enumerate(days):
        if not signals.get(day):
            continue
        past = [pd.DataFrame.from_dict(history[d], orient="index", columns=(*FIELDS, "adj_factor"))
                for d in days[max(0, i-5):i+1]]
        focus_rank = 0
        for rank, (row, strategies) in enumerate(signals[day], 1):
            # Rank before excluding any unobservable or missing outcomes.
            focus_rank += row["is_focus"]
            code = row["ts_code"]
            bar = history[day].get(code)
            if bar is None or not _positive(bar.close) or abs(bar.close - row["close"]) > 0.0001:
                excluded["close_mismatch"] += 1
                continue
            check = prior_test(past, code)
            label = check["label"] if check else "回踩不可比"
            tested[label] += 1
            tags.update(strategies)
            groups = {*strategies, label, "市场/" + regimes[day],
                      "focus" if row["is_focus"] else "observe",
                      "score75" if row["focus_score"] >= 75 else "below75"}
            if rank <= 10:
                groups.add("top10")
            if row["is_focus"] and focus_rank <= 10:
                groups.add("focus_top10")
            for h in HORIZONS:
                if i+h >= len(days):
                    counts[h]["pending"] += 1
                    continue
                status, result = _path([history[d].get(code) for d in days[i+1:i+h+1]])
                counts[h][status] += 1
                if result is not None:
                    valid[h].append((day, *result, groups))
    return {"excluded": dict(excluded), "strategy_hits": dict(tags), "prior_ma5": dict(tested),
            "horizons": {str(h): {"coverage": dict(counts[h]), **_breakdown(valid[h], days, h)}
                         for h in HORIZONS}}


def run(cache, sessions=125, end=None, cohort="all"):
    if not 1 <= sessions <= 250:
        raise ValueError("需 1 到 250 个交易日")
    if cohort not in {"all", "bound", "unbound"}:
        raise ValueError("未知批次范围")
    now = datetime.now(SHANGHAI)
    dates, cal_versions = calendar(cache, now, historical_end=end)
    if len(dates) < sessions + 5:
        raise ValueError("交易日历不足")
    days = dates[-sessions:]
    path = cache / "strategy.db"
    rows, stamp = _pool_rows(path, days[0], days[-1])
    excluded, failures, versions = Counter(), Counter(), {}
    signals = _signals(rows, days, now, excluded)
    receipts, batches = {}, Counter()
    for day in list(signals):
        kind = _cohort(cache, day, receipts, now)
        batches[kind] += 1
        if kind == "invalid" or cohort not in ("all", kind):
            excluded["invalid_receipt" if kind == "invalid" else "other_cohort"] += len(signals.pop(day))
    if cohort == "all" and batches["bound"] and batches["unbound"]:
        raise ValueError("存在两类系统池，请分别传 --cohort bound 与 --cohort unbound")
    history, regimes = {}, {}
    study_days = dates[-sessions-5:]
    for i, day in enumerate(study_days):
        # A security needs at most five prior bars and five subsequent outcomes.
        codes = {r["ts_code"] for d in study_days[max(0, i-5):i+6] for r, _ in signals.get(d, ())}
        if codes:
            history[day], regimes[day] = _load_day(cache, day, now, codes, day in signals, versions, failures)
        else:
            history[day], regimes[day] = {}, UNKNOWN
    report = evaluate(study_days, signals, history, regimes, excluded)
    checked_calendar(cal_versions)
    if any((p.exists() or p.is_symlink()) if v is None else _version(p, 8192) != v
           for p, v in receipts.items()):
        raise ValueError("核验期间批次发生变化，结果作废")
    if _stable_db(path) != stamp or any(_version(p, 4 << 20) != v for p, v in versions.items()):
        raise ValueError("核验期间输入发生变化，结果作废")
    return {"start": days[0], "end": days[-1], "sessions": sessions, "saved_rows": len(rows),
            "requested_cohort": cohort, "batch_days": dict(batches),
            "days_with_signals": len(signals), "partition_gaps": dict(failures), **report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", type=int, default=125)
    parser.add_argument("--end", help="已闭合交易日 YYYYMMDD，默认用站内交易日历")
    parser.add_argument("--cohort", choices=["bound", "unbound", "all"], default="all",
                        help="按是否有同日匹配的系统池摘要分组，默认拒绝混合")
    args = parser.parse_args()
    print(json.dumps(run(Path("data_cache"), args.sessions, args.end, args.cohort),
                     ensure_ascii=False, allow_nan=False))
