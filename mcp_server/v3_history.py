"""One-symbol, closed-bar history using website prices, adjustments and indicator functions."""
from bisect import bisect_right
from datetime import datetime
from hashlib import sha256
import re

import pandas as pd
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


def stock_frame(a, code, calendar_days):
    """Pair each day before adjustment. Broken pairs terminate the usable suffix."""
    days = []
    for d in reversed(a.days[-530:]):
        if not all((a.root/folder/(d+".parquet")).is_file()
                   for folder in ("tushare_daily","tushare_adj_factor")):
            break
        days.append(d)
    _require(len(days)>=2)
    # Reuse the bounded, single-symbol Arrow reader and the website's qfq implementation.
    reader = base._Partitions(a.root, code, a.now)
    reader.deadline = a.deadline
    rows = list(reader.daily_suffix(days[::-1]))
    extra = base._Partitions(a.root,code,a.now)
    extra.deadline = a.deadline
    factors = []
    for item in rows:
        try:
            rec = extra.one("tushare_adj_factor",item["trade_date"],["adj_factor"])
            _require(rec["adj_factor"]>0)
            factors.append(rec)
        except BAD:
            break
    _require(len(factors)>=2)
    raw = base.daily._validated_daily(pd.DataFrame(rows[:len(factors)][::-1]))
    _require(raw.trade_date.tolist()==a.days[-len(raw):])
    raw,adjustments = extend_stock(a,code,calendar_days,raw,pd.DataFrame(factors))
    frame = base.daily._validated_daily(base.daily._qfq_or_error(raw,adjustments))
    for files in (reader,extra):
        files.check()
        a.versions.update(files.paths)
        a.bytes += files.bytes
    return frame,dict(zip(raw.trade_date,raw.close))


def rps(a, code, day, close):
    """Use the actual historic v45 cross-section. Never rank one stock against itself."""
    path = a.root/"factor_table"/(day+"_v45.parquet")
    try:
        a.watch(path,day,32<<20)
        with pq.ParquetFile(path) as pf:
            _require(4000<=pf.metadata.num_rows<=10000 and pf.num_row_groups<=64 and
                     sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups))<=96<<20)
            df = pf.read(columns=["ts_code","close","rps50","rps120"],use_threads=False).to_pandas()
        _require(df.ts_code.is_unique and df.ts_code.notna().all())
        row = df.loc[df.ts_code==code].iloc[0]
        _require(abs(float(row.close)-close)<0.005)
        return [round(float(x),4) if pd.notna(x) and 0<=x<=100 else None for x in (row.rps50,row.rps120)]
    except BAD:
        return [None,None]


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
        if stop-len(points)<249:
            gaps.add("warmup")
        for row in points:
            strength = [None,None]
            if stock and freq=="D":
                strength = rps(a,code,row["end"],prices[row["end"]])
                if None in strength:
                    gaps.add("rps")
            tables["bars"].append(bar_columns(code,freq,row,strength))
        if period!="all" and stop>len(points):
            cursor = revision+"."+str(offset+len(points))
    if factors:
        _require(factors==factor_revision(a,used))
    if not tables["cycle"] or tables["cycle"][0][-1] is None:
        gaps.add("cycle")
    return dict(tables=tables,missing=sorted(gaps),covered=len(frame),total=expected,next=cursor)
