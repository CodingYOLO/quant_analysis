"""Run with python -B -m scripts.check_desk_chan START END. Local daily cache only.

Print counts and latencies, never a security identifier, price, or position.
The sample is fixed using the first day. Failed instruments are not replaced.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
import argparse
import json
from pathlib import Path
import re
from statistics import median

import pandas as pd
import pyarrow.parquet as pq

from app.strategy.desk_chan import analyze, review_updates
from app.strategy.desk_chan_quality import ObservationBook, replay
from app.strategy.desk_structure import Structure, daily_replay, index_replay
from app.strategy.mcp_p1_local import _qfq_or_error, _validated_daily
from mcp_server.p0_preview import SHANGHAI


ROOT = Path(__file__).resolve().parents[1] / "data_cache"


def _read(group, name, columns, symbols=None):
    path = ROOT / group / name
    if path.resolve() != path or not path.is_file():
        raise ValueError("missing or redirected input")
    stat = path.stat()
    table = pq.read_table(
        path, columns=columns, use_threads=False,
        filters=None if symbols is None else [("ts_code", "in", symbols)],
    )
    check = path.stat()
    if (stat.st_ino, stat.st_size, stat.st_mtime_ns) != (
            check.st_ino, check.st_size, check.st_mtime_ns):
        raise ValueError("partition changed while reading")
    return table.to_pandas()


def _calendar(start, end):
    period = [datetime.strptime(x, "%Y%m%d") for x in (start, end)]
    if (not all(re.fullmatch(r"[0-9]{8}", x) for x in (start, end))
            or not 0 < (period[1]-period[0]).days <= 1800):
        raise ValueError("use an ordered window of at most 1800 calendar days")
    expected = pd.date_range(*period).strftime("%Y%m%d").tolist()
    calendars = []
    for path in sorted((ROOT / "tushare_trade_cal").glob("*.parquet")):
        match = re.fullmatch(r"([0-9]{8})_([0-9]{8})\.parquet", path.name)
        if not match or match[1] > start or match[2] < end:
            continue
        cal = _read("tushare_trade_cal", path.name, ["cal_date", "is_open"])
        cal["cal_date"] = cal.cal_date.astype(str)
        cal = cal[cal.cal_date.between(start, end)].sort_values("cal_date")
        if cal.cal_date.tolist() != expected or not cal.is_open.isin([0, 1]).all():
            raise ValueError("incomplete calendar")
        calendars.append(cal[cal.is_open == 1].cal_date.tolist())
    if not calendars or not calendars[0] or any(ds != calendars[0] for ds in calendars):
        raise ValueError("no consistent calendar")
    return calendars[0], len(calendars)


def _partitions(group, days, names, fields):
    frames = []
    for day in days:
        part = _read(group, day+".parquet", ["ts_code", "trade_date", *fields], names)
        if not part.trade_date.astype(str).eq(day).all():
            raise ValueError("wrong partition date")
        frames.append(part)
    return pd.concat(frames, ignore_index=True)


def _verify_prefixes(result, state, frame):
    # Only the price basis is held constant. The incremental pass has no
    # access to a future high, low, pivot, signal or indicator.
    growing = Structure(state.ends, state.basis)
    journal = ObservationBook(growing)
    events = []
    for t, row in zip(state.ends, frame.itertuples(index=False), strict=True):
        growing.feed(t, as_of=t, basis=state.basis, high=row.high, low=row.low,
                     open_=row.open, close=row.close, volume=float(row.vol),
                     volume_basis=state.volume_basis[growing.count])
        events.extend(journal.on_bar())
        prefix = analyze(growing)
        for scale, data in result.items():
            for key, rows in data.items():
                stamp = "observed" if key == "notices" else "known"
                if prefix[scale][key] != [r for r in rows if getattr(r, stamp) <= t]:
                    raise AssertionError(f"historical revision in {scale}/{key}")
    if events != replay(state):
        raise AssertionError("first-visible evidence differs from replay")
    locked = Counter((e.label, e.at, e.observed, e.guard) for e in events if e.state == "已锁定")
    reference = review_updates(("stroke", n) for n in result["stroke"]["notices"])
    expected = Counter((n.label, n.at, n.observed, n.guard) for _, n in reference if n.stage == "结构候选")
    if locked != expected:
        raise AssertionError("provisional lifecycle changed confirmed candidates")
    return events


def _quality(events, state, counts, by_label, timing):
    """Measure after publication. A changed endpoint is not retrospectively renamed.

    This audit is deliberately outside the signal module and cannot feed it.
    """
    index = {t:i for i,t in enumerate(state.ends)}
    live, seen, priority_keys = {}, set(), set()
    for event in events:
        status, key = event.state, event.key
        j = index[event.observed]
        kinds = by_label.setdefault(event.label, Counter())
        if status == "形成中":
            if key in seen:
                raise AssertionError("duplicate watch")
            seen.add(key)
            if event.priority == "重点观察":
                priority_keys.add(key)
            live[key] = status
            timing["visible"].append(j-index[event.at])
            counts[event.priority] += 1
            counts[event.quality.assessment] += 1
            outcome = "形成中"
        elif status == "已锁定":
            if live[key] != "形成中":
                raise AssertionError("unexpected lock")
            live[key] = status
            timing["lead"].append(j-index[event.visible])
            outcome = status
        else:
            before = live.pop(key)
            outcome = ("锁定前" if before == "形成中" else "锁定后") + status
        counts[outcome] += 1
        kinds[outcome] += 1
        if key in priority_keys:
            counts["重点_"+outcome] += 1
        if status not in ("形成中", "已锁定"):
            continue
        # Independent three-bar observation. No same-bar return and no
        # extrapolation where the sample ends during the follow-up period.
        groups = [status]
        if event.priority == "重点观察":
            groups.append("重点")
        for group in groups:
            if j+3 >= state.count:
                counts[group+"_缺后续三根"] += 1
                continue
            counts[group+"_可观察三根"] += 1
            if (state.closes[j+3]-state.closes[j])*event.side > 0:
                counts[group+"_第三根同向"] += 1
            if any((state.lows[k] <= event.guard if event.side > 0 else state.highs[k] >= event.guard)
                   for k in range(j+1, j+4)):
                counts[group+"_三根内触界"] += 1
    counts["末端待定"] += sum(x == "形成中" for x in live.values())
    counts["重点_末端待定"] += sum(live.get(k) == "形成中" for k in priority_keys)


def _stocks(days, size, panel=0):
    if not 1 <= size <= 100 or panel not in range(5):
        raise ValueError("use 1-100 samples, panel 0-4")
    names = _read("tushare_daily", days[0]+".parquet", ["ts_code", "trade_date"])
    if not names.trade_date.astype(str).eq(days[0]).all():
        raise ValueError("sample basis differs from first day")
    universe = sorted({x for x in names.ts_code if isinstance(x,str)
                       and re.fullmatch(r"(?:[03][0-9]{5}\.SZ|6[0-9]{5}\.SH)", x)})
    if len(universe) < size * (5 if panel else 1):
        raise ValueError("insufficient first-day sample")
    # Panel zero is the original sample. An equally spaced interleave gives
    # four disjoint cross-checks for the same first day and fixed size.
    chosen = [universe[(5*i+panel)*len(universe)//(size*5)] for i in range(size)]
    raw = _partitions("tushare_daily", days, chosen, ["high", "low", "open", "close", "vol"])
    adj = _partitions("tushare_adj_factor", days, chosen, ["adj_factor"])
    for name in chosen:
        yield name, raw[raw.ts_code == name], adj[adj.ts_code == name]


def _indexes(start, end):
    folder = ROOT / "tushare_index_range"
    for p in sorted(folder.glob(f"*_{start}_{end}.parquet")):
        symbol = p.name.split("_")[0]
        if not re.fullmatch(r"[0-9]{6}\.(SH|SZ)", symbol):
            continue
        columns = ["ts_code", "trade_date", "high", "low", "open", "close", "vol"]
        yield symbol, _read(folder.name, p.name, columns), None


def verify(start, end, size, indices=False, panel=0):
    if indices and panel:
        raise ValueError("index samples have no panels")
    days, calendars = _calendar(start, end)
    now = datetime.now(SHANGHAI)
    if days[-1]+"150000" > now.strftime("%Y%m%d%H%M%S"):
        raise ValueError("window includes an open or future day")
    source = _indexes(start,end) if indices else _stocks(days, size, panel)
    totals, delays = {}, {}
    counts_by_stage, counts_by_label = Counter(), {}
    timing = {"visible": [], "lead": []}
    valid = n_seen = 0
    for name, x, y in source:
        n_seen += 1
        try:
            if indices:
                state = index_replay(x, days, name, as_of=now)
                frame = _validated_daily(x)
            else:
                state = daily_replay(x, y, days, as_of=now)
                frame = _validated_daily(_qfq_or_error(_validated_daily(x), y))
        except ValueError:
            continue
        result = analyze(state)
        events = _verify_prefixes(result, state, frame)
        _quality(events, state, counts_by_stage, counts_by_label, timing)
        valid += 1
        for scale, data in result.items():
            counts = totals.setdefault(scale, Counter())
            counts.update({k: len(rows) for k, rows in data.items()})
            counts.update("raw_"+s.label for s in data["signals"])
            counts.update(n.stage for n in data["notices"])
            reviews = review_updates((scale, event) for event in data["notices"])
            counts["unique_candidates"] += sum(n.stage=="结构候选" for _,n in reviews)
            for n in data["notices"]:
                if n.stage == "结构候选":
                    counts.update(["valid_"+n.label])
                    delays.setdefault(scale, []).append(n.delay_bars)
    if not valid:
        raise ValueError("no complete instruments")
    if counts_by_stage["形成中"] != sum(counts_by_stage[k] for k in
                                      ("已锁定","锁定前已替换","锁定前失效","末端待定")):
        raise AssertionError("watch accounting incomplete")
    return dict(first=days[0], last=days[-1], calendars=calendars, sessions=len(days),
                sample=n_seen, complete=valid, excluded=n_seen-valid, prefixes=valid*len(days),
                basis="index_points" if indices else "fixed_qfq", panel=None if indices else panel,
                observation_counts=counts_by_stage, by_label=counts_by_label,
                median_bars={k:median(xs) for k,xs in timing.items() if xs},
                counts=totals, median_delay={k: median(xs) for k, xs in delays.items()})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("start")
    cli.add_argument("end")
    cli.add_argument("--size", type=int, default=10)
    cli.add_argument("--panel", type=int, choices=range(5), default=0)
    cli.add_argument("--indices", action="store_true", help="exact-range cached index files only")
    args = cli.parse_args()
    print(json.dumps(verify(args.start, args.end, args.size, args.indices, args.panel),
                     ensure_ascii=False, indent=2))
