"""One-symbol, closed-bar history using website prices, adjustments and indicator functions."""
from bisect import bisect_right
from contextlib import ExitStack, closing
import sqlite3
from datetime import datetime
from hashlib import sha256
import math
import os
import re
import time

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from app.strategy import trend_stage
from mcp_server import v3_series as base, v3_research_contract as wire
from mcp_server.closed_research import _require, _version
from mcp_server.v3_research import BAD


def wider_calendar(a, versions):
    """Prefer a covering existing exchange calendar. Never invent exchange weekdays."""
    folder = a.root/"tushare_trade_cal"
    _require(not folder.is_symlink())
    candidates = []
    for i,path in enumerate(folder.iterdir()):
        _require(i<12000)
        match = re.fullmatch(r"([0-9]{8})_([0-9]{8})\.parquet",path.name)
        if match and match[1]<a.days[0] and match[2]>=a.day:
            candidates.append(path)
    for path in sorted(candidates)[:4]:
        try:
            v = _version(path,2<<20)
            with pq.ParquetFile(path) as pf:
                _require(1<=pf.metadata.num_rows<=10000 and pf.num_row_groups<=32)
                rows = pf.read(columns=["cal_date","is_open"],use_threads=False).to_pylist()
            dates = {str(r["cal_date"]):r["is_open"] for r in rows}
            _require(len(dates)==len(rows))
            first = path.stem[:8]
            expected = pd.date_range(first,a.day).strftime("%Y%m%d").tolist()
            _require(expected and len(expected)<=10000 and all(dates.get(d) in (0,1) for d in expected))
            days = [d for d in expected if dates[d]]
            _require(days[-len(a.days):]==a.days)
            versions[path] = v
            return days
        except BAD:
            continue
    return a.days


def extend_stock(a, code, days, raw, adj):
    """Extend only with a single, matching OHLCV/factor pair; verify every overlap."""
    folder = a.root/"tushare_stock_daily"
    if not folder.is_dir() or folder.is_symlink():
        return raw,adj
    pattern = re.compile(re.escape(code)+r"_([0-9]{8})_([0-9]{8})\.parquet")
    candidates = []
    first = raw.trade_date.iloc[0]
    for i,p in enumerate(folder.iterdir()):
        if i>=12000:
            return raw,adj
        m = pattern.fullmatch(p.name)
        if m and m[1]<first<=m[2]<=a.day:
            candidates.append((p,m[1],m[2]))
    for path,start,end in sorted(candidates)[:3]:
        try:
            needed = [day for day in days if start<=day<=end]
            _require(len(needed)>=2 and needed[0]<first<=needed[-1])
            joined = []
            for src,cols,recent in ((path,[*base.daily.OHLC,"vol"],raw),
                                    (a.root/"tushare_stock_adj"/path.name,["adj_factor"],adj)):
                a.watch(src,needed[-1],4<<20)
                with pq.ParquetFile(src) as pf:
                    _require(1<=pf.metadata.num_rows<=7200 and pf.num_row_groups<=64 and
                             sum(pf.metadata.row_group(j).total_byte_size for j in range(pf.num_row_groups))<=16<<20)
                    part = pf.read(columns=["ts_code","trade_date",*cols],use_threads=False).to_pandas()
                _require(part.ts_code.eq(code).all() and part.ts_code.notna().all() and part.trade_date.is_unique)
                part = part.loc[part.trade_date>=needed[0],["trade_date",*cols]].sort_values("trade_date")
                _require(part.trade_date.tolist()==needed)
                overlap = part.loc[part.trade_date>=first,cols].to_numpy(dtype=float)
                latest = recent.sort_values("trade_date").iloc[:len(overlap)][cols].to_numpy(dtype=float)
                _require(len(overlap)>0 and abs(overlap-latest).max()<1e-7)
                joined.append(pd.concat([part.loc[part.trade_date<first],recent],ignore_index=True))
            longer = base.daily._validated_daily(joined[0])
            _require(longer.trade_date.tolist()==days[-len(longer):])
            _require(joined[1].adj_factor.between(1e-10,1e10).all())
            return longer,joined[1]
        except BAD:
            continue
    return raw,adj


def _select_day(path, day, fields, symbols):
    """Read the footer once and project only the columns needed for this date."""
    with pq.ParquetFile(path) as pf:
        meta = pf.metadata
        _require(0 < meta.num_rows <= 10000 and 0 < meta.num_row_groups <= 64 and
                 sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups)) <= 16<<20)
        table = pf.read(columns=["ts_code","trade_date",*fields],use_threads=False)
    _require(len(table.column_names)==2+len(fields))
    codes = table["ts_code"]
    take = (pc.equal(codes,symbols[0].as_py()) if len(symbols)==1
            else pc.is_in(codes,value_set=symbols))
    rows = table.filter(take)
    _require(len(rows)<=len(symbols))
    out = {}
    for row in rows.to_pylist():
        code = row.pop("ts_code")
        _require(code not in out and str(row.pop("trade_date"))==day)
        _require(all(type(x) in (int,float) and math.isfinite(x) for x in row.values()))
        out[code] = row
    return out


def _hint(stream, offset, size):
    if hasattr(os,"posix_fadvise") and hasattr(os,"POSIX_FADV_WILLNEED"):
        try:
            os.posix_fadvise(stream.fileno(),offset,size,os.POSIX_FADV_WILLNEED)
        except OSError:
            pass  # Optional kernel hint. The checked read is still mandatory.


def _date_pairs(a):
    """Bound Linux readahead to a small window. Decode only one file at a time."""
    totals = [0,0]
    sources = (("tushare_daily",(*base.daily.OHLC,"vol")),("tushare_adj_factor",("adj_factor",)))
    days = a.days[-530:][::-1]
    for start in range(0,len(days),8):
        window = []
        for day in days[start:start+8]:
            pair = []
            for i,(folder,fields) in enumerate(sources):
                path = a.root/folder/(day+".parquet")
                try:
                    size = a.watch(path,day,4<<20)[2]
                except FileNotFoundError:
                    yield from window
                    return
                totals[i] += size
                _require(totals[i]<=192<<20)
                if hasattr(os,"posix_fadvise"):
                    with path.open("rb") as stream:
                        _hint(stream,0,size)
                pair.append((path,fields))
            window.append((day,pair))
        yield from window


def _paired_suffix(a, codes):
    """One scan per partition for the whole selection. Stop each symbol at its first gap."""
    active = set(codes)
    _require(0 < len(active)==len(codes)<=100)
    result = {code:[] for code in codes}
    symbols = pa.array(sorted(active),type=pa.large_string())
    for day,pair in _date_pairs(a):
        _require(time.monotonic()<a.deadline)
        prices,adjustments = (_select_day(path,day,fields,symbols) for path,fields in pair)
        present = active.intersection(prices,adjustments)
        for code in present:
            factor = adjustments[code]["adj_factor"]
            _require(factor>0)
            result[code].append(dict(trade_date=day,**prices[code],adj_factor=factor))
        if not present:
            break
        if present!=active:
            active = present
            symbols = pa.array(sorted(active),type=pa.large_string())
    return result


def stock_frame(a, code, calendar_days):
    """Only a separately verified pair of ranges may extend an incomplete archive."""
    rows = _paired_suffix(a,[code])[code]
    _require(len(rows)>=2 and time.monotonic()<a.deadline)
    paired = pd.DataFrame(rows[::-1])
    raw = base.daily._validated_daily(paired.drop(columns="adj_factor"))
    adjustments = paired[["trade_date","adj_factor"]]
    _require(raw.trade_date.tolist()==a.days[-len(raw):])
    if len(calendar_days)>len(raw):
        raw,adjustments = extend_stock(a,code,calendar_days,raw,adjustments)
    frame = base.daily._validated_daily(base.daily._qfq_or_error(raw,adjustments))
    return frame,dict(zip(raw.trade_date,raw.close))


def _rps_page(a, code, dates, prices):
    """Prefetch only the v45 footer and four selected column chunks, latest dates first."""
    cols = ["ts_code","close","rps50","rps120"]
    result = {}
    for start in range(0,len(dates),8):
        with ExitStack() as stack:
            files,parts = {},{}
            for day in dates[start:start+8]:
                path = a.root/"factor_table"/(day+"_v45.parquet")
                try:
                    size = a.watch(path,day,32<<20)[2]
                    stream = stack.enter_context(path.open("rb"))
                    _hint(stream,max(0,size-65536),min(65536,size))
                    files[day] = (stream,size)
                except BAD:
                    continue
            for day,(stream,size) in files.items():
                try:
                    pf = stack.enter_context(pq.ParquetFile(stream))
                    meta = pf.metadata
                    _require(4000<=meta.num_rows<=10000 and 0<meta.num_row_groups<=64 and
                             sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups))<=96<<20)
                    indices = [pf.schema.names.index(c) for c in cols]
                    for i in range(meta.num_row_groups):
                        for j in indices:
                            chunk = meta.row_group(i).column(j)
                            offset = chunk.dictionary_page_offset or chunk.data_page_offset
                            length = chunk.total_compressed_size
                            if 0<=offset<size and 0<length<=size-offset:
                                _hint(stream,offset,length)
                    parts[day] = pf
                except BAD:
                    continue
            for day,pf in parts.items():
                _require(time.monotonic()<a.deadline)
                try:
                    data = pf.read(columns=cols,use_threads=False)
                    codes = data["ts_code"]
                    _require(not codes.null_count and pc.count_distinct(codes).as_py()==len(codes))
                    row = data.filter(pc.equal(codes,code)).to_pylist()[0]
                    _require(abs(float(row["close"])-prices[day])<0.005)
                    result[day] = [round(float(x),4) if pd.notna(x) and 0<=x<=100 else None
                                   for x in (row["rps50"],row["rps120"])]
                except BAD:
                    continue
        _require(time.monotonic()<a.deadline)
    return result


def bar_columns(code, freq, row, strength):
    values = row["indicators"]
    nums = []
    for k, fields in (("ma","ma5 ma10 ma20 ma60 ma120 ma250"),
                      ("macd_12_26_9","dif dea hist"),("boll_20_2","mid upper lower"),("kdj_9_3_3","k d j")):
        nums.extend((values[k] or {}).get(f) for f in fields.split())
    return [code,freq,row["end"],*[row[k] for k in ("open","high","low","close","vol")],*nums,*strength]


def phase(code, monthly):
    cycle = trend_stage._cycle_position(monthly)
    if not cycle["ok"]:
        return []
    end = monthly.trade_date.iloc[-1]
    runs = trend_stage._segment_stages(monthly)
    current = runs[-1]["stage"] if runs and runs[-1]["end"]==end else None
    return [[code,end,len(monthly),cycle["pct"],current]]


def factor_revision(a, days):
    # Include absent days too. A late or corrected RPS file invalidates a D-page cursor.
    parts = []
    for day in days:
        p = a.root/"factor_table"/(day+"_v45.parquet")
        try:
            parts.append((day,_version(p,32<<20)))
        except BAD:
            parts.append((day,None))
    return sha256(repr(parts).encode()).hexdigest()


def _db_version(db):
    # Never create a sidecar or ignore a live writer's journal.
    for suffix in ("-wal","-shm","-journal"):
        side = db.with_name(db.name + suffix)
        _require(not side.exists() and not side.is_symlink())
    return _version(db, 32<<20)


def _basket(db, dates, now, *, explain_gaps=False):
    stamp = _db_version(db)
    _require(2<=len(dates)<=21 and dates==sorted(set(dates)))
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro&immutable=1",
                                 uri=True,timeout=.1)) as con:
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        _require(con.execute("SELECT freq,unit,lag_days,enabled FROM metric_meta "
                             "WHERE code='etf_share_chg'").fetchall()==[("daily","亿份",1,1)])
        rows = con.execute("SELECT trade_date,as_of,source,is_stale,value,ingested_at "
                           "FROM macro_daily WHERE code='etf_share_chg' AND trade_date BETWEEN ? AND ? "
                           "ORDER BY trade_date LIMIT 21",(dates[1],dates[-1])).fetchall()
    _require(stamp==_db_version(db) and len(rows)==len(set(r[0] for r in rows))
             and all(r[0] in dates[1:] for r in rows))
    by_date = {r[0]:r for r in rows}
    history = []
    for prev, d in zip(dates, dates[1:]):
        item = dict(label_day=d, expected_as_of=prev, delta_yi=None, gap="missing")
        if d in by_date:
            _,as_of,source,stale,value,at = by_date[d]
            try:
                written = datetime.strptime(at,"%Y-%m-%d %H:%M:%S").replace(tzinfo=base.SHANGHAI)
                _require(written<=now and written.strftime("%Y%m%d")>=prev and as_of==prev
                         and source=="tushare:fund_share" and type(value) in (int,float)
                         and math.isfinite(value) and abs(value)<1e10)
                # macro.sync counts calendar lag from Saturday even if the first
                # exchange session to see Friday's number is Monday. Do not
                # override the producer's stale bit or export a disputed value.
                if (explain_gaps and stale==1 and
                        (datetime.strptime(d,"%Y%m%d")-datetime.strptime(prev,"%Y%m%d")).days>1):
                    item["gap"]="calendar_lag_conflict"
                    history.append(item)
                    continue
                _require(stale==0)
                item.update(delta_yi=value, ingested_at=written.isoformat(), gap=None)
            except (TypeError,ValueError):
                item["gap"]="stale" if stale else "unverified"
        history.append(item)
    values = [v["delta_yi"] for v in history if not v["gap"]]
    return dict(scope="宽基ETF篮子", source="TuShare fund_share / macro_daily", unit="亿份",
                history=history, coverage=len(values)/len(history), available=not history[-1]["gap"],
                sum_yi=math.fsum(values) if len(values)==len(history) else None,
                note="按上一交易日份额变化，缺日断开。不代表单只ETF、净申购金额或当日资金。")


def basket_window(a):
    """Optional single read, independent of the benchmark. Never open a live journal."""
    try:
        db = a.root/"macro.db"
        stamp = _db_version(db)
        _require(len(a.days)>=21 and stamp[3]<=a.now.timestamp()*1e9)
        result = _basket(db,a.days[-21:],a.now,explain_gaps=True)["history"]
        _require(stamp==_db_version(db))
        return result
    except BAD + (sqlite3.Error,):
        return []


def history(a, opts, versions):
    stock = opts["kind"]=="stock"
    etf = opts["kind"]=="etf"
    code = opts["code"]
    tables = dict(bars=[],periods=[],levels=[],cycle=[],returns=[])
    gaps = set()
    if etf:
        ref = wire.REFERENCES[code]
        tables["fund"] = [[code,ref,None,None,None]]
        code = ref
        gaps.update(("fund_daily","fund_nav","fund_shares","net_creation","weights","constituents"))
    following = base._next_open(a.root,a.day,versions)
    days = wider_calendar(a,versions)
    if stock:
        frame, prices = stock_frame(a, code, days)
        expected = len(days)
    else:
        frame,path,stamp,_,expected_days = base.index_frame(a.root,code,a.now,days)
        _require(a.watch(path,a.day,4<<20)==stamp)
        expected = len(expected_days)
        if path.stem.split("_")[1]<days[0]:
            gaps.add("history")
    if len(frame)<expected:
        gaps.add("history")
    used = frame.trade_date.tolist()
    returns = [round(float(100*(frame.close.iloc[-1]/frame.close.iloc[-n-1]-1)),4)
               if len(frame)>n else None for n in (1,5,20)]
    tables["returns"].append([code,used[0],len(frame),*returns])
    levels = base.build_key_levels(frame)
    if levels:
        for side in ("support","resistance"):
            for band in levels[side]:
                tables["levels"].append([code,side,float(band["low"]),float(band["high"]),
                                         float(band["dist_pct"]),"/".join(band["srcs"])])
    else:
        gaps.add("levels")
    # Bind subsequent pages to the same dates, adjusted prices and file identities.
    period = opts["period"]
    factors = factor_revision(a,used) if stock and period=="D" else None
    revision = sha256(repr((code,a.day,period,factors,sorted((p.name,v) for p,v in a.versions.items()),
                            sorted((p.name,v) for p,v in versions.items()))).encode()).hexdigest()[:24]
    offset = 0
    if opts["cursor"]:
        key,raw = opts["cursor"].split(".")
        _require(key==revision)
        offset = int(raw)
    cursor = ""
    for freq,rule in base.daily.FREQUENCIES.items():
        bars, finished = base.daily._closed_periods(frame,rule,a.day,following)
        if bars.empty:
            gaps.add("warmup")
            continue
        labels = [used[bisect_right(used, end)-1] for end in bars.trade_date]
        last = float(bars.close.iloc[-1])
        mean = float(bars.close.tail(20).mean()) if len(bars)>=20 else None
        tables["periods"].append([code,freq,len(bars),labels[-1],last,round(mean,4) if mean else None,
                                  round(100*(last/mean-1),4) if mean else None,not finished])
        if freq=="M":
            tables["cycle"] = phase(code,bars.assign(trade_date=labels))
        if period not in ("all",freq):
            continue
        stop = len(bars)-offset
        _require(stop>0)
        # Restrict the causal prefix, not the warm-up history of the page.
        points = base.series(bars.iloc[:stop],labels[:stop],opts["count"],long_averages=True)
        strengths = (_rps_page(a,code,[p["end"] for p in reversed(points)],prices)
                     if stock and freq=="D" else {})
        if stop-len(points)<249:
            gaps.add("warmup")
        for row in points:
            strength = [None,None]
            if stock and freq=="D":
                strength = strengths.get(row["end"],[None,None])
                if None in strength:
                    gaps.add("rps")
            tables["bars"].append(bar_columns(code,freq,row,strength))
        if period!="all" and stop>len(points):
            cursor = revision+"."+str(offset+len(points))
    if factors:
        _require(factors==factor_revision(a,used))
    if not tables["cycle"] or tables["cycle"][0][-1] is None:
        gaps.add("cycle")
    result = dict(tables=tables,missing=sorted(gaps),covered=len(frame),total=expected,next=cursor)
    if opts.get("with_basket"):
        result["basket"] = basket_window(a)
    return result
