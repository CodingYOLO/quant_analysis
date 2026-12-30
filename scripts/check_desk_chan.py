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
    for t, row in zip(state.ends, frame.itertuples(index=False), strict=True):
        growing.feed(t, as_of=t, basis=state.basis, high=row.high, low=row.low,
                     open_=row.open, close=row.close)
        prefix = analyze(growing)
        for scale, data in result.items():
            for key, rows in data.items():
                stamp = "observed" if key == "notices" else "known"
                if prefix[scale][key] != [r for r in rows if getattr(r, stamp) <= t]:
                    raise AssertionError(f"historical revision in {scale}/{key}")


def _stocks(days, size):
    if not 1 <= size <= 100:
        raise ValueError("use 1-100 samples")
    names = _read("tushare_daily", days[0]+".parquet", ["ts_code", "trade_date"])
    if not names.trade_date.astype(str).eq(days[0]).all():
        raise ValueError("sample basis differs from first day")
    universe = sorted({x for x in names.ts_code if isinstance(x,str)
                       and re.fullmatch(r"(?:[03][0-9]{5}\.SZ|6[0-9]{5}\.SH)", x)})
    if len(universe) < size:
        raise ValueError("insufficient first-day sample")
    chosen = [universe[i*len(universe)//size] for i in range(size)]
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


def verify(start, end, size, indices=False):
    days, calendars = _calendar(start, end)
    now = datetime.now(SHANGHAI)
    if days[-1]+"150000" > now.strftime("%Y%m%d%H%M%S"):
        raise ValueError("window includes an open or future day")
    source = _indexes(start,end) if indices else _stocks(days, size)
    totals, delays = {}, {}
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
        _verify_prefixes(result, state, frame)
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
    return dict(first=days[0], last=days[-1], calendars=calendars, sessions=len(days),
                sample=n_seen, complete=valid, excluded=n_seen-valid, prefixes=valid*len(days),
                basis="index_points" if indices else "fixed_qfq",
                counts=totals, median_delay={k: median(xs) for k, xs in delays.items()})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("start")
    cli.add_argument("end")
    cli.add_argument("--size", type=int, default=10)
    cli.add_argument("--indices", action="store_true", help="exact-range cached index files only")
    args = cli.parse_args()
    print(json.dumps(verify(args.start, args.end, args.size, args.indices), ensure_ascii=False, indent=2))
