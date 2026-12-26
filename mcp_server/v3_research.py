"""Bounded, site-only, closed-cache studies. No provider, cron, user store or HTTP client."""
from datetime import datetime
from itertools import accumulate, takewhile
import json
import math
import re
import time

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from mcp_server import v3_research_contract as wire
from mcp_server.closed_research import _require, _version, _finite
from mcp_server.p0_preview import SHANGHAI

BAD = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError)


class Archive:
    """A single read set. Recheck every accepted file including ctime before returning."""
    def __init__(self, root, now, days):
        self.root, self.now, self.days = root, now, days
        self.day = days[-1]
        self.versions = {}
        self.deadline = time.monotonic() + 3.55
        self.bytes = 0

    def watch(self, path, day, bound=2<<20, *, curve=False):
        _require(time.monotonic() < self.deadline and len(self.versions) < 1300)
        v = _version(path, bound)
        stamp = datetime.fromtimestamp(v[3]/1e9, SHANGHAI)
        _require(stamp <= self.now and stamp.strftime("%Y%m%d%H%M%S") >= day+("093000" if curve else "150000"))
        _require(self.versions.get(path, v) == v)
        if path not in self.versions:
            _require(self.bytes+v[2] < 480<<20)
            self.bytes += v[2]
        self.versions[path] = v
        return v

    def load(self, folder, file, day, *, curve=False):
        path = self.root/folder/file
        self.watch(path, day, curve=curve)
        with path.open("rb") as f:
            raw = f.read((2<<20)+1)
        _require(len(raw) == self.versions[path][2])
        result = json.loads(raw)
        _require(type(result) is dict)
        return result

    def check(self):
        _require(all(_version(path, 32<<20) == v for path, v in self.versions.items()))
        return max(datetime.fromtimestamp(v[3]/1e9, SHANGHAI) for v in self.versions.values()).isoformat()


def number(value):
    return value if _finite(value) and abs(value) < 1e14 else None


def label(value):
    return value if type(value) is str and wire.LABEL.fullmatch(value) else None


def unique(rows, key="sector"):
    out = {}
    for row in rows:
        name = label(row.get(key))
        if name:
            _require(name not in out)
            out[name] = row
    return out


def diagnosis(a, d):
    doc = a.load("sector_diagnosis", d+"_L2_v10.json", d)
    _require(doc["end"]==d and doc["level"]=="L2" and doc["flow_map"]["dates"][-1]==d)
    return doc


def fixed_table(a, folder, day, fields, minimum=1):
    import pyarrow.parquet as pq
    path = a.root/folder/(day+".parquet")
    a.watch(path,day,4<<20)
    with pq.ParquetFile(path) as pf:
        _require(minimum<=pf.metadata.num_rows<=10000 and pf.num_row_groups<=64 and
                 sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups))<=16<<20)
        frame = pf.read(columns=["ts_code","trade_date",*fields],use_threads=False).to_pandas()
    _require(frame.trade_date.eq(day).all() and frame.trade_date.notna().all()
             and frame.ts_code.is_unique and frame.ts_code.notna().all())
    return frame


def money(a, day):
    from app.data.moneyflow import main_net_wan, MAIN_FLOW_COLS
    frame = fixed_table(a,"tushare_moneyflow",day,MAIN_FLOW_COLS,4000)
    _require(frame[list(MAIN_FLOW_COLS)].ge(0).all().all())
    values = main_net_wan(frame)/1e4
    _require(values.notna().all() and all(math.isfinite(x) for x in values))
    return values


def weekly(a, folder):
    close = datetime.strptime(a.day,"%Y%m%d").replace(hour=15,tzinfo=SHANGHAI)
    path = a.root/folder/close.strftime("%GW%V.parquet")
    v = _version(path,2<<20)
    when = datetime.fromtimestamp(v[3]/1e9,SHANGHAI)
    _require(when<=close and when.isocalendar()[:2]==close.isocalendar()[:2])
    _require(time.monotonic()<a.deadline and a.versions.get(path,v)==v)
    if path not in a.versions:
        _require(len(a.versions)<1300 and a.bytes+v[2] < 480<<20)
        a.bytes += v[2]
        a.versions[path] = v
    return path, close


def prior_industries(a, days, base, mapped):
    """Only absent archives. Use the site's dated SW membership and canonical order definition."""
    from app.strategy.sw_membership import members_asof
    import pyarrow.parquet as pq
    try:
        path,_ = weekly(a,"tushare_sw_member_hist")
        with pq.ParquetFile(path) as pf:
            _require(4000<=pf.metadata.num_rows<=100000 and pf.num_row_groups<=64)
            hist = pf.read(columns=["ts_code","in_date","out_date","l2_name"],use_threads=False).to_pandas()
        for date in ("in_date","out_date"):
            hist[date] = hist[date].astype("string")
    except BAD:
        return []
    used = []
    for d in days:
        if time.monotonic() >= a.deadline-0.4:
            break
        try:
            groups = members_asof(hist,d,"L2")
            m = money(a,d)
            lookup = {c:name for name,codes in groups.items() for c in codes}
            _require(len(lookup)==sum(map(len,groups.values())))
            totals = m.groupby(m.index.map(lookup)).sum(min_count=1)
            for name in base:
                if name in totals and math.isfinite(totals[name]):
                    mapped[name,d] = round(float(totals[name]),3)
            used.append(d)
        except BAD:
            continue
    return used


def _read_map(a, folder, names, codes, remaining):
    """Filter in Arrow before materializing pairs. Only retain the requested intersections."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    from collections import defaultdict
    wanted = set(names)
    _require(0<len(wanted)<=5000 and all(label(s) for s in wanted))
    _require(codes is None or 0<len(codes)<=10000)
    targets = pa.array(sorted(wanted),type=pa.large_string())
    pool = None if codes is None else pa.array(sorted(codes),type=pa.large_string())
    path,_ = weekly(a,folder)
    groups = defaultdict(set)
    skipped = kept = scanned = 0
    with pq.ParquetFile(path) as pf:
        meta = pf.metadata
        _require(0<meta.num_rows<=128*16384 and 0<pf.num_row_groups<=128 and
                 sum(meta.row_group(i).total_byte_size for i in range(pf.num_row_groups))<=16<<20)
        for batch in pf.iter_batches(16384,columns=["concept_name","member_code"],use_threads=False):
            _require(time.monotonic()<a.deadline and 0<len(batch)<=16384 and batch.nbytes<=16<<20)
            scanned += len(batch)
            labels = batch.column("concept_name").dictionary_encode()
            symbols = batch.column("member_code")
            valid_name = pc.take(pa.array([bool(label(x)) for x in labels.dictionary.to_pylist()],
                                           type=pa.bool_()),labels.indices)
            valid_code = pc.match_substring_regex(symbols,r"^[0-9]{6}\.(SH|SZ|BJ)$")
            valid = pc.fill_null(pc.and_(valid_name,valid_code),False)
            skipped += len(batch)-pc.sum(valid).as_py()
            select = pc.and_(valid,pc.is_in(batch.column("concept_name"),value_set=targets))
            if pool is not None:
                select = pc.and_(select,pc.is_in(symbols,value_set=pool))
            subset = batch.filter(select)
            if not len(subset):
                continue
            pairs = pa.Table.from_batches([subset]).group_by(
                ["concept_name","member_code"],use_threads=False).aggregate([])
            for name,code in zip(pairs["concept_name"].to_pylist(),pairs["member_code"].to_pylist()):
                group = groups[name]
                if code not in group:
                    kept += 1
                    _require(kept<=remaining)
                    group.add(code)
        _require(scanned==meta.num_rows and time.monotonic()<a.deadline)
    return groups,scanned,skipped,kept


def members(a, names, codes=None):
    """One source per concept. Use the site's wide-first mapping for limit-up ladders."""
    groups = {}
    requested = set(names)
    _require(0<len(requested)<=5000)
    a.member_origins = {}
    scanned = skipped = 0
    remaining = 450000
    order = wire.MAPS if codes is None else (wire.MAPS[1],wire.MAPS[0])
    for folder in order:
        needed = requested-groups.keys()
        if not needed:
            break
        try:
            found,rows,invalid,n = _read_map(a,folder,needed,codes,remaining)
        except FileNotFoundError:
            continue
        except BAD:
            # An invalid supplementary map cannot erase already verified themes.
            _require(time.monotonic()<a.deadline and groups)
            continue
        remaining -= n
        scanned += rows
        skipped += invalid
        groups.update(found)
        a.member_origins.update(dict.fromkeys(found,folder))
        if codes is not None:
            # Absence of a limit-up in this universe must not trigger a second universe.
            break
    if scanned:
        a.member_sample = [[scanned,skipped]]
    return groups


def member_breadth(a, names):
    """A daily v45 comparison under the last known weekly map, not a historic constituents API."""
    from mcp_server.context_cache import _Files
    member = members(a,names)
    files = _Files(a.root,a.now)
    fields = ("above_ma5","above_ma20","above_ma60")
    factor = files.read("factor_table",a.day,"close "+" ".join(fields),lower=4000)
    raw = fixed_table(a,"tushare_daily",a.day,["close"],4000)
    _require(factor.ts_code.is_unique)
    joined = factor.merge(raw,on="ts_code",suffixes=("_v45","_daily"),validate="one_to_one")
    joined = joined[(joined.close_daily-joined.close_v45).abs()<0.005].set_index("ts_code")
    a.versions.update(files.seen)
    result = []
    for name in names:
        codes = member.get(name,set())
        if not codes:
            continue
        frame = joined.loc[joined.index.intersection(codes)]
        row = [name,len(codes),len(frame)]
        for k in fields:
            valid = frame[k].dropna()
            _require(valid.isin([False,True]).all())
            row.extend([len(valid),round(float(valid.mean())*100,2) if len(valid) else None])
        result.append(row)
    return result


def leaders(a):
    """Use site scoring and deduplication on time-bounded cached samples. Never call build_mainline."""
    from app.strategy import mainline, concept_flow
    from app.factors.theme_wide import _is_junk_concept
    flows = fixed_table(a,"ths_concept_flow",a.day,["name","net_amount","pct_change"],50)
    _require(flows.name.is_unique)
    industry = {r.name:dict(today_net=float(r.net_amount),today_pct=float(r.pct_change))
                for r in flows.itertuples() if label(r.name) and _finite(r.net_amount) and _finite(r.pct_change)
                and not (_is_junk_concept(r.name) or concept_flow._is_non_theme(r.name)
                         or concept_flow._broad_reason(r.name))}
    net = money(a,a.day).to_dict()
    limit = fixed_table(a,"tushare_limit_U",a.day,["name","limit_times","open_times","amount","limit"])
    stocks = {r.ts_code:dict(code=r.ts_code,name=r.name,limit_times=int(r.limit_times),
                              open_times=int(r.open_times),amount_yi=float(r.amount)/1e8)
              for r in limit.itertuples() if r.limit=="U" and label(r.name)
              and _finite(r.limit_times) and r.limit_times>=1 and _finite(r.open_times) and r.open_times>=0
              and _finite(r.amount) and r.amount>=0}
    _require(stocks and set(stocks)<=set(net))
    # _build_line uses only the day's limit-up intersection for its ladder and lead.
    member = members(a,industry,stocks)
    cards = []
    for name,codes in sorted(member.items()):
        card = mainline._build_line(name,sorted(codes),stocks,industry,net)
        if card:
            cards.append(card)
    mainline._score_lines(cards)
    kept = mainline._dedupe_lines(sorted(cards,key=lambda r:-r["score"]))
    return [[r["concept"],r["score"],r["zt_count"],r["max_lb"],r["n_tiers"],r["today_net"],
             r["today_pct"],r["lead"]["name"],r["lead"]["open_times"],len(r["merged"]),
             len(cards),len(kept)] for r in kept[:5]]


def industry_days(a, days, doc, base):
    """Use the most specific daily close. A missing old file may be covered by dated snapshots."""
    mapped = {}
    absent = []
    for i in reversed(range(len(days))):
        d = days[i]
        try:
            part = doc if d==a.day else diagnosis(a, d)
            labels = part["flow_map"]["dates"][-5:]
            _require(labels==a.days[a.days.index(d)-4:a.days.index(d)+1] and len(labels)==5)
            singles = unique(part["sectors"])
            for name, item in singles.items():
                if name in base:
                    value = number(item.get("net_today"))
                    mapped[name,d] = value
                    five_day = item.get("net5")
                    if d==a.day and number(five_day) is not None:
                        history = base[name].get("net_seq", [])
                        if len(history)==5:
                            for key, v in zip(labels[:-1],history[:-1]):
                                mapped.setdefault((name,key), number(v))
        except FileNotFoundError:
            absent.append(d)
        except BAD:
            for name in base:
                mapped[name,d] = None
    # Never mix a recalculation into a corrupt or partially written diagnostic partition.
    needed = [d for d in absent if not any((name,d) in mapped for name in base)]
    a.reconstructed = prior_industries(a,needed,base,mapped) if needed else []
    return {name: [(mapped.get((name,d)), None) for d in days] for name in base}


def concept_days(a, days, base):
    """Same THS code AND name for both returns and net amounts. Never reuse a stale f1d."""
    import pyarrow.parquet as pq
    data = {}
    for d in days:
        path = a.root/"ths_concept_flow"/(d+".parquet")
        try:
            a.watch(path,d)
            with pq.ParquetFile(path) as pf:
                _require(50<=pf.metadata.num_rows<=5000 and pf.num_row_groups<=32 and
                         sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups))<=8<<20)
                cols = ["ts_code","name","trade_date","net_amount","pct_change"]
                if d==a.day and "company_num" in pf.schema.names:
                    cols.append("company_num")
                rows = pf.read(columns=cols,
                               use_threads=False).to_pylist()
            _require(all(r["trade_date"]==d and type(r["ts_code"]) is str and r["ts_code"] for r in rows)
                     and len(set(r["ts_code"] for r in rows))==len(rows))
            data[d] = unique(rows,"name")
        except BAD:
            continue
    today = data.get(a.day,{})
    a.company_counts = {k:int(n) for k,item in today.items()
                        if (n:=number(item.get("company_num"))) is not None and 0<n<=10000 and n==int(n)}
    out = {}
    for name in base:
        current = today.get(name)
        values = []
        for d in days:
            item = data.get(d,{}).get(name)
            if current and item and item["ts_code"]==current["ts_code"]:
                pct = number(item["pct_change"])
                values.append((number(item["net_amount"]), pct if pct is not None and abs(pct)<=100 else None))
            else:
                values.append((None,None))
        out[name] = values
    return out


def net(values, n):
    seq = values[-n:]
    if len(seq)==n and all(x is not None for x in seq):
        return round(math.fsum(seq), 5)


def trend_rows(a, kind):
    try:
        doc = a.load("sector_mtf", f"{kind}_{a.day}_v2.json", a.day)
        _require(doc["ok"] is True and doc["kind"]==kind and doc["end"]==a.day
                 and len(doc["rows"])==doc["n"])
        _require(type(doc["unfinished_month"]) is bool and type(doc["sector_events"]) is list)
        return unique(doc["rows"]), doc["sector_events"], doc["unfinished_month"]
    except BAD:
        return {}, [], None


def styles(totals):
    from app.strategy.style_radar import _compute_styles
    # Only expose money-flow fields. The style helper fills absent prices with zeros internally.
    inputs = [dict(theme_name=name, money_flow_1d=t[1], money_flow_5d=t[5])
              for name,t in totals.items() if t[5] is not None]
    return [[s.style,s.n,s.flow_1d_yi,s.flow_5d_yi,s.rank_1d,s.rank_5d,s.rotation]
            for s in _compute_styles(inputs)]


def sectors(a, opts):
    from app.strategy.sector_attribution import _compound_pct, _diverge
    from mcp_server.v3_series import trajectory
    kind, window = opts["kind"], opts["window"]
    industry = kind=="industry"
    days = a.days[-60:]
    doc = diagnosis(a,a.day)
    base = unique(r for r in doc["flow_rows"] if r["kind"]==("行业" if industry else "概念"))
    _require(base and len(base)<=1500)
    stats = unique(doc["sectors"]) if industry else {}
    trends, events, partial = trend_rows(a,kind)
    tracks = (industry_days(a,days,doc,base) if industry else concept_days(a,days,base))
    series = {k:[x for x,_ in row] for k,row in tracks.items()}
    totals = {k:{n:net(row,n) for n in wire.WINDOWS} for k,row in series.items()}
    sign = -1 if opts["direction"]=="in" else 1
    ranks = sorted((k for k,t in totals.items() if t[window] is not None),
                   key=lambda k:(sign*totals[k][window],k))
    order = {name:i for i,name in enumerate(ranks,1)}
    names = [k for k in opts["names"] if k in base] if opts["names"] else ranks[:opts["limit"]]
    gaps = {"membership"}
    if len(names)<len(opts["names"]):
        gaps.add("selected")
    if not ranks:
        gaps.add("ranking")
    if any(t[60] is None for t in totals.values()):
        gaps.add("history")
    tables = dict(windows=[],sectors=[],events=[],path=[],strength=[])
    if partial is not None:
        tables["trend_clock"] = [[partial]]
    for n in wire.WINDOWS:
        v = [t[n] for t in totals.values() if t[n] is not None]
        tables["windows"].append([n,len(v),sum(x>0 for x in v),sum(x<0 for x in v),v.count(0)])
    if industry:
        tables["rebuilt"] = [[d] for d in sorted(a.reconstructed)]
        tables["styles"] = styles(totals)
        if not tables["styles"]:
            gaps.add("styles")
        gaps.add("daily_returns")
    else:
        try:
            tables["members"] = member_breadth(a,names)
        except BAD:
            tables["members"] = []
        tables["member_sources"] = [[r[0],a.member_origins[r[0]],a.company_counts.get(r[0])]
                                    for r in tables["members"]]
        if len(tables["members"])!=len(names) or any(
                a.company_counts.get(r[0])!=r[1] or any(r[j]<r[1] for j in (2,3,5,7))
                for r in tables["members"]):
            gaps.add("breadth")
        if tables["members"]:
            gaps.discard("membership")
    for name in names:
        src, t, values = base[name], totals[name], series[name]
        p = values[-window:]
        ok = t[window] is not None
        path = trajectory(list(accumulate(p))) if ok and window>=2 else {}
        pct5 = [x for _,x in tracks[name][-5:]]
        ret5 = (number(src.get("ret5")) if industry else
                _compound_pct(pct5) if len(pct5)==5 and None not in pct5 else None)
        trend = trends.get(name,{})
        z = src.get("penz_seq") or []
        meta = stats.get(name,{})
        tables["strength"].append([name,number(meta.get("pen5")),number(meta.get("pen_z")),
                                   number(z[-1]) if isinstance(z,list) and z else None])
        if not trend:
            gaps.add("trend")
        breadth = [number(stats.get(name,{}).get("ma"+str(n))) for n in (5,20,60)]
        if industry and any(x is None or not 0<=x<=100 for x in breadth):
            gaps.add("breadth")
        change = round(2*t[5]-t[10],5) if t[10] is not None else None
        tables["sectors"].append([name,order.get(name),number(src.get("n")),
            *[t[n] for n in wire.WINDOWS],sum(x is not None for x in p),
            sum(x>0 for x in p) if ok else None,
            len(list(takewhile(lambda x:x>0,reversed(p)))) if ok else None,
            path.get("peak_gain_yi"),path.get("surrendered_yi"),path.get("retained_pct"),
            change,number(src.get("pen_accel")),ret5,_diverge(t[5],ret5)["tag"] or None,
            *[x if x is not None and 0<=x<=100 else None for x in breadth],
            label(trend.get("monthly_dir")),label(trend.get("weekly_rhythm")),
            number(trend.get("ret5")),number(trend.get("ret20")),number(trend.get("rank_jump"))])
        for d,(value,pct) in zip(days,tracks[name]):
            tables["path"].append([name,d,value,pct])
        for e in [e for e in events if type(e) is dict and e.get("name")==name][:6]:
            if label(e.get("level")) and label(e.get("event")):
                tables["events"].append([name,e["level"],e["event"]])
    return dict(tables=tables,covered=len(ranks),total=len(base),missing=sorted(gaps))


def sentiment(a):
    folder = a.root/"sentiment"
    _require(not folder.is_symlink())
    candidates = []
    for i,p in enumerate(folder.iterdir()):
        _require(i<4096)
        match = re.fullmatch(r"(\d{8})_(\d{1,3}|\d{8})\.json",p.name)
        if match:
            start, end = match.groups()
            if (len(end)<8 and start==a.day or len(end)==8 and start<=a.day<=end):
                candidates.append(p)
    for p in sorted(candidates,key=lambda x:x.lstat().st_mtime_ns,reverse=True)[:8]:
        try:
            d = a.load("sentiment",p.name,a.day)
            days = d["dates"]
            _require(1<=len(days)<=530 and days==a.days[-len(days):])
            layers = d.get("breadth") or {}
            def field(values,i,lo,hi):
                if type(values) is list and len(values)==len(days):
                    v = number(values[i])
                    if v is not None and lo<=v<=hi:
                        return v
            rows = [[day,*[field(layers.get(k),i,0,100) for k in ("all","micro","mid","large")],
                     field(d.get("limit_up"),i,0,10000),field(d.get("limit_down"),i,0,10000),
                     field(d.get("amount"),i,0,100)] for i,day in enumerate(days)][-60:]
            _require(any(x is not None for x in rows[-1][1:]))
            hot = [[r["theme"],r["count"],label(r["stocks"][0])] for r in (d.get("hot_themes") or [])[:6]
                   if type(r) is dict and label(r.get("theme")) and type(r.get("count")) is int
                   and r["count"]>0 and type(r.get("stocks")) is list and r["stocks"]]
            return rows, hot
        except BAD:
            continue
    return [],[]


def market(a, opts):
    gaps = {"live"}
    tables = dict(curve=[],sentiment=[],themes=[])
    try:
        tables["sentiment"],tables["themes"] = sentiment(a)
    except BAD:
        pass
    if opts.get("with_mainline"):
        try:
            tables["leaders"] = leaders(a)
        except BAD:
            tables["leaders"] = []
        if not tables["leaders"]:
            gaps.add("mainline")
    for key in ("sentiment","themes"):
        if not tables[key]:
            gaps.add(key)
    sentiment_rows = tables["sentiment"]
    if sentiment_rows:
        tables["sentiment_sample"] = [[len(sentiment_rows),sum(r[1] is not None for r in sentiment_rows),
                                        sum(None not in r[1:5] for r in sentiment_rows)]]
    curves = {}
    for day in a.days[-6:]:
        try:
            raw = a.load("market_vol_curve",day+".json",day,curve=True)
            values = {k:v for k,v in raw.items() if wire.bucket_ok(k) and number(v) is not None and v>0}
            ordered = sorted(values)
            # These JSON files contain HHMM keys only. Require the recording date
            # and a write no earlier than the final observed three-minute bucket.
            version = a.versions[a.root/"market_vol_curve"/(day+".json")]
            recorded = datetime.fromtimestamp(version[3]/1e9, SHANGHAI)
            _require(ordered and recorded.strftime("%Y%m%d")==day and recorded.strftime("%H%M")>=ordered[-1]
                     and all(values[s]<=values[t] for s,t in zip(ordered,ordered[1:])))
            curves[day] = values
        except BAD:
            continue
    today = curves.pop(a.day,{})
    chosen = [opts["bucket"]] if opts["bucket"] else sorted(today)
    complete = 0
    for b in chosen:
        if b not in today:
            continue
        base = [c[b] for c in curves.values() if b in c]
        mean = math.fsum(base)/len(base) if len(base)>=3 else None
        complete += int(mean is not None)
        tables["curve"].append([b,round(today[b]/1e8,4),round(mean/1e8,4) if mean else None,
                                len(base),round(100*(today[b]/mean-1),3) if mean else None])
    if not complete or complete<len(chosen):
        gaps.add("curve")
    return dict(tables=tables,missing=sorted(gaps),covered=complete,total=len(chosen))


def read(cache, now, day, args, *, historical_end=None):
    from mcp_server.v3_series import calendar, checked_calendar
    wire.encode(args)
    days, versions = calendar(cache, now, historical_end)
    _require(days[-1]==day and len(days)>=60)
    a = Archive(cache,now,days)
    if args["kind"]=="market":
        data = market(a,args)
    elif args["kind"] in ("industry","concept"):
        data = sectors(a,args)
    else:
        from mcp_server.v3_history import history
        data = history(a,args,versions)
    checked_calendar(versions)
    if hasattr(a,"member_sample"):
        data["tables"]["map_sample"] = a.member_sample
    stamps = {}
    for path,version in a.versions.items():
        key = path.parent.name
        stamps[key] = max(stamps.get(key,0),version[3])
    data["file_times"] = {k:datetime.fromtimestamp(v/1e9,SHANGHAI).isoformat() for k,v in stamps.items()}
    data["id"] = wire.identifier(args,day)
    _require(len(json.dumps(data,ensure_ascii=False,allow_nan=False).encode())<63000)
    return data, a.check()


def mount(router, read, run, permitted):
    @router.get("/v3/research")
    async def study(request: Request):
        raw = request.headers.getlist(wire.HEADER)
        if len(raw)!=1 or request.scope["query_string"]:
            raise HTTPException(422,"Expected a single study")
        try:
            args = wire.decode(raw[0])
            grants = wire.required(args)
        except (ValueError,TypeError,KeyError,RecursionError):
            raise HTTPException(422,"Invalid selection") from None
        if not grants<=permitted():
            raise HTTPException(403,"Scope disabled")
        result = await read(run,"research",args,grants)
        if not grants<=permitted():
            raise HTTPException(403,"Scope changed")
        return JSONResponse(result,headers={"Cache-Control":"private, no-store"})
