"""Read-only, selected universe. No saved pools, web page builders or provider calls."""
from datetime import datetime
from hashlib import sha256
import json
import math
import time

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from mcp_server import v3_signal_contract as wire, v3_pool, v2_screen, v3_series
from mcp_server.v3_research import Archive, BAD, SHANGHAI, _require
from mcp_server.factor_screen_preview import load_existing_factor_cache

PATTERNS = dict(shrink10="pat_shrink_pullback_ma10",shrink20="pat_shrink_pullback_ma20",
                platform="pat_platform_breakout")
EXTRA = ("ma5 ma10 ma20_slope volume_ratio main_net_amount main_net_3d roe netprofit_yoy "
         "inst_net_yi ret20 sector_strong roe_yr dt_netprofit_yoy debt_to_assets").split()


def numeric(x):
    return float(x) if pd.notna(x) and not isinstance(x,(bool,str)) and math.isfinite(float(x)) and abs(float(x))<1e16 else None


def flag(x):
    return bool(x) if pd.notna(x) and x in (0,1) else None


def flags(states):
    return "".join("?" if i is None else "1" if i else "0" for i in states)


def bounded(path, keys, size, minimum=4000):
    with pq.ParquetFile(path) as pf:
        meta = pf.metadata
        _require(minimum<=meta.num_rows<=10000 and 0<meta.num_row_groups<=64
                 and sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups))<=size)
        table = pf.read(columns=keys,use_threads=False)
        _require(table.column_names==keys)
        return table


def factors(a, symbols):
    """Pin daily and v45 once. Let the original plan resolve names, codes and aliases."""
    day = a.day
    paths = [a.root/"factor_table"/(day+"_v45.parquet"),a.root/"tushare_daily"/(day+".parquet")]
    sig = [a.watch(path,day,32<<20) for path in paths]
    for path in paths:
        bounded(path,["ts_code"],96<<20)
    df,meta = load_existing_factor_cache(a.root,as_of_date=a.now.strftime("%Y%m%d"),required_day=day)
    _require(df is not None and meta["daily_cross_checked"])
    args = dict(wire.pool.DEFAULTS,symbols=symbols,keys=[],industry="",preset="",filters=[])
    plan = v3_pool.Plan(args,v2_screen)
    base = plan.evaluate(df,sig,day)
    codes = {r[0] for r in base["rows"]}
    for code in tuple(codes):
        try:
            # No expanded quote grant. 302 uses the listed-GEM check on the original screen.
            wire.stock_code(code)
        except BAD:
            codes.remove(code)
            base["resolved"]=["invalid" if x==code else x for x in base["resolved"]]
    presets = {k:v2_screen.presets()[k][0] for k in wire.PRESETS}
    rules = {k:v2_screen.site._FACTOR_INDEX[k] for k in
             [*PATTERNS.values(),*(x for group in presets.values() for x in group)]}
    wanted = {*EXTRA,*[d["col"] for d in rules.values()]} - set(df)
    with pq.ParquetFile(paths[0]) as pf:
        cols = sorted(wanted & set(pf.schema_arrow.names))
    extra = bounded(paths[0],["ts_code",*cols],96<<20).to_pandas()
    _require(extra.ts_code.equals(df.ts_code))
    selected = df.loc[df.ts_code.isin(codes)].copy()
    selected[cols] = extra.loc[selected.index,cols]
    tests = {}
    for key,d in rules.items():
        col = d["col"]
        if col not in selected:
            continue
        ok = selected[col].map(flag if d["op"] in ("true","false") else numeric).notna()
        if col=="above_ma20":
            ok &= selected.ma20.gt(0)
        tests[key] = v2_screen.site._apply_condition(selected.loc[ok],d).to_dict()
    rows = {}
    for i,r in selected.iterrows():
        m = {k:numeric(r.get(k)) for k in wire.METRICS if k in selected}
        if m["rps120"] is not None and not 0<=m["rps120"]<=100:
            m["rps120"]=None
        for k in ("ma5","ma10","ma20","ma60"):
            if (m.get(k) or 0)<=0:
                m[k]=None
        if m["ma20"]:
            m["distance20"]=round(100*(m["close"]/m["ma20"]-1),4)
        checks = {k:tests.get(label,{}).get(i) for k,label in PATTERNS.items()}
        for key,items in presets.items():
            values = [tests.get(k,{}).get(i) for k in items]
            checks[key] = None if None in values else all(values)
        rows[r.ts_code] = dict(m=m,checks=checks,strong=flag(r.get("sector_strong")))
    for code,name,industry,*_ in base["rows"]:
        if code in rows:
            rows[code].update(name=name,industry=industry if wire.studies.LABEL.fullmatch(industry) else "")
    return base["resolved"],rows,len(df)


def partition(a, folder, day, keys, codes, minimum=4000, optional=()):
    """One read for the whole pool. Quarantine duplicates and bad cells by symbol."""
    path = a.root/folder/(day+".parquet")
    try:
        a.watch(path,day,4<<20)
        extra = []
        if optional:
            with pq.ParquetFile(path) as pf:
                extra = [k for k in optional if k in pf.schema_arrow.names]
        table = bounded(path,["ts_code","trade_date",*keys,*extra],16<<20,minimum)
        subset = table.filter(pc.is_in(table["ts_code"],value_set=pa.array(list(codes),type=pa.large_string())))
    except BAD:
        return {}
    out,seen = {},set()
    for r in subset.to_pylist():
        code = r.pop("ts_code")
        if code in seen:
            out.pop(code,None)
            continue
        seen.add(code)
        if str(r.pop("trade_date"))==day and all(wire.finite(r[k]) for k in keys):
            out[code]=dict(r,trade_date=day)
    return out


def financial(a,rows):
    from app.strategy.chip_cost import _main_frame
    from app.strategy.sector_attribution import _diverge
    chips = partition(a,"tushare_cyq_perf_all",a.day,
        ["cost_15pct","cost_50pct","cost_85pct","weight_avg","winner_rate"],rows,
        optional=("cost_5pct","cost_95pct"))
    prior = (partition(a,"tushare_cyq_perf_all",a.days[-21],
             ["cost_15pct","cost_50pct","cost_85pct","winner_rate"],rows) if len(a.days)>20 else {})
    keys = [f"{side}_{size}_{field}" for side in ("buy","sell") for size in ("lg","elg")
            for field in ("vol","amount")]
    orders = [partition(a,"tushare_moneyflow",day,keys,rows) for day in reversed(a.days[-20:])]
    for code,row in rows.items():
        m = row["m"]
        c = chips.get(code)
        if c and 0<c["cost_15pct"]<=c["cost_50pct"]<=c["cost_85pct"] and c["weight_avg"]>0 and 0<=c["winner_rate"]<=100:
            m.update(p15=c["cost_15pct"],p50=c["cost_50pct"],p85=c["cost_85pct"],
                     average_cost=c["weight_avg"],winner_pct=c["winner_rate"],
                     width_pct=round(100*(c["cost_85pct"]-c["cost_15pct"])/c["cost_50pct"],4),
                     nonwinner_pct=round(100-c["winner_rate"],4))
            lo,hi = c.get("cost_5pct"),c.get("cost_95pct")
            if wire.finite(lo) and wire.finite(hi) and 0<lo<=m["p15"] and hi>=m["p85"]:
                m.update(p05=lo,p95=hi)
            old = prior.get(code)
            if old and 0<old["cost_15pct"]<=old["cost_50pct"]<=old["cost_85pct"] and 0<=old["winner_rate"]<=100:
                prior_width = 100*(old["cost_85pct"]-old["cost_15pct"])/old["cost_50pct"]
                m.update(winner_delta20_pp=round(m["winner_pct"]-old["winner_rate"],4),
                         width_delta20_pp=round(m["width_pct"]-prior_width,4))
        # The historical v45 three-day factor may silently skip unavailable days.
        # The displayed time series and the score use only contiguous partitions.
        reported = m.get("main_net_amount")
        m["main_net_amount"] = m["main_net_3d"] = None
        row["orders"] = [0,None,None,None,None]
        path = []
        for batch in orders:
            if code not in batch or any(batch[code][k]<0 for k in keys):
                break
            path.append(batch[code])
        if not path:
            continue
        try:
            series = _main_frame(pd.DataFrame(path))
            _require(series.date.tolist()==a.days[-len(path):])
            # Source precision is 0.01 wan. Round each daily difference to yuan
            # before classifying zero, never count floating noise as a positive day.
            net = [round(v*100) / 1e6 for v in series.namt.tolist()]
            _require(all(wire.finite(v) for v in net))
            _require(reported is None or abs(net[-1]-reported)<=.0000011)
        except BAD:
            continue
        row["orders"][0]=len(net)
        m["main_net_amount"]=net[-1]
        if len(net)>=3:
            m["main_net_3d"]=round(math.fsum(net[-3:]),6)
        if len(net)>=5:
            row["orders"][1:] = [sum(x<0 for x in net[-5:]),sum(x==0 for x in net[-5:]),
                                 round(math.fsum(net[-5:-3]),6),round(math.fsum(net[-3:-1]),6)]
            m.update(net5=round(math.fsum(net[-5:]),6),positive5=sum(x>0 for x in net[-5:]))
            if m["ret5"] is not None:
                tag = _diverge(m["net5"],m["ret5"])["tag"]
                row["checks"].update(bull_div=tag=="暗流",bear_div=tag=="顶背离")
        if len(net)>=10:
            m["prior5"]=round(math.fsum(net[-10:-5]),6)
        if len(net)==20:
            m["net20"]=round(math.fsum(net),6)


def bull(a,rows):
    from app.strategy import stock_pool, bull_hunter, ambush_board
    path = a.root/"bull_signal_table"/(a.day+".parquet")
    try:
        a.watch(path,a.day,8<<20)
        keys = ("ts_code close above_ma5 above_ma10 above_ma20 above_ma60 slope_up ma_bull_short "
                "breakout pct_chg turnover popular main_flow_3d is_pullback change_7d rev_form "
                "industry rps50 amount_yi bias20 dist_high vol_ratio").split()
        data = bounded(path,keys,32<<20,1).to_pandas(ignore_metadata=True).set_index("ts_code",verify_integrity=True)
        top = set(data.nlargest(stock_pool._FLOW_FOLLOW_TOPN,"amount_yi").index)
    except BAD:
        return
    for code in rows.keys() & set(data.index):
        try:
            rec = data.loc[code].to_dict()
            m = rows[code]["m"]
            _require(abs(rec["close"]-m["close"])<.001 and all(
                isinstance(v,bool) or wire.finite(v) for k,v in rec.items() if k!="industry"))
            matches = stock_pool._match_strategies(rec,code in top,{})
            score = [fn(rec)[0] for fn in (bull_hunter._flow_score,bull_hunter._pos_score,bull_hunter._vol_score)]
            m.update(ambush_flow=score[0],ambush_position=score[1],ambush_volume=score[2],
                     ma_structure=stock_pool._ma_score(rec))
            rows[code]["checks"].update(ambush=ambush_board.stock_gate(rec),
                **{k:k in matches for k in ("breakout","pullback","flow_follow","reversal")})
        except BAD:
            continue


def quality(row):
    m = row["m"]
    def passes(key,fn):
        v = m.get(key)
        return fn(v) if v is not None else None
    growth = (m.get("roe"),m.get("netprofit_yoy"))
    return flags([passes("rps120",lambda x:x>=70),passes("ma20",lambda x:m["close"]>x),
                  passes("ma20_slope",lambda x:x>0),passes("net5",lambda x:x>0),row["strong"],
                  growth[0]>=8 and growth[1]>0 if None not in growth else None])


def scout(k, extra):
    from dataclasses import asdict
    from app.backtest import strategy_scout as source
    definitions = source._signal_defs()
    for key in wire.SCOUT:
        sd = definitions[key]
        # Reuse the site's horizon and confidence adjustment. Only observed forward bars.
        sample = [r["rets"][5] for r in source._occurrences(k,sd,k.trade_date.iloc[-60])
                  if 5 in r["rets"]]
        scored = source._score_signal(key,sd["label"],asdict(source._agg(5,sample)),4)
        extra[key+"_n"]=len(sample)
        if len(sample)>=4:
            extra[key+"_t5_pct"]=round(scored.avg_return,4)
            extra[key+"_score"]=round(scored.score,4)


def setup_evidence(k, metrics):
    """Separate prior support tests from descriptive levels rebuilt after the close."""
    from app.factors import core
    from app.strategy import key_levels
    chips = {f"cost_{n}pct":metrics.get(f"p{n:02}") for n in (5,50,95)}
    levels = key_levels.build_key_levels(k,chips=chips)
    packed = [[[b["low"],b["high"],[wire.LEVEL_KEYS.index(src) for src in b["srcs"]]]
               for b in levels[side]] for side in ("support","resistance")]
    # Yesterday's band excludes today's low and today's chip distribution.
    # Both frames are on the same qfq anchor. A deep gap below support cannot
    # count as a successful test just because it set a new 20-day low.
    prior = key_levels.build_key_levels(k.iloc[:-1])
    observations = None
    if prior and prior["entry_zone"] and (k.vol.iloc[-6:]>0).all():
        close,vol = k.close,k.vol
        px,low,high = (float(x.iloc[-1]) for x in (close,k.low,k.high))
        zone = prior["entry_zone"]
        lower,upper = zone["low"],zone["high"]
        test = low<=upper and high>=lower and low<close.iloc[-2] and close.iloc[-2]>=lower
        observations = [str(k.trade_date.iloc[-2]),lower,upper,
                        round(float(core.pullback_quality_score(close,vol,k.open,k.low)),3),
                        round(core.volume_ratio(vol),5),round(100*core.ma_slope(close,20,lookback=3),5),
                        round((px-low)/(high-low),5) if high>low else None,
                        flags([test,px<lower,px>=upper,core.is_shrink_volume(vol),
                               core.has_lower_shadow(k.open.iloc[-1],low,px),
                               px>=float(close.tail(20).mean()),core.ma_slope(close,20)>0,
                               low<lower,px>float(k.high.iloc[-2])])]
    return [*packed,observations]


def detail(a,codes,rows):
    """Decode dates, not individual symbols. Keep the contiguous suffix for each stock."""
    from app.factors.wyckoff import lps_entry
    from app.strategy import key_levels, resonance
    from app.strategy import mcp_p1_local as core
    paths = {c:[] for c in codes}
    active = set(codes)
    for d in reversed(a.days[-150:]):
        if not active:
            break
        daily = partition(a,"tushare_daily",d,[*core.OHLC,"vol"],active,minimum=1)
        adj = partition(a,"tushare_adj_factor",d,["adj_factor"],active,minimum=1)
        active.intersection_update(daily,adj)
        for c in tuple(active):
            if adj[c]["adj_factor"]<=0:
                active.remove(c)
            else:
                paths[c].append(dict(daily[c],adj_factor=adj[c]["adj_factor"]))
    for code,path in paths.items():
        row = rows[code]
        m, extra = row["m"],row["depth"]
        extra["bars"]=len(path)
        lv = None
        if len(path)>=60:
            try:
                pair = pd.DataFrame(path[::-1])
                raw = core._validated_daily(pair.drop(columns="adj_factor"))
                _require(abs(raw.close.iloc[-1]-m["close"])<.001)
                k = core._validated_daily(core._qfq_or_error(raw,pair[["trade_date","adj_factor"]]))
                lv = key_levels.build_key_levels(k)
                for side in ("support","resistance"):
                    if lv[side]:
                        b = lv[side][0]
                        extra[side+"_low"],extra[side+"_high"]=b["low"],b["high"]
                try:
                    row["setup"] = setup_evidence(k,m)
                except BAD:
                    row["setup"] = None
                if len(k)>=90:
                    sig = lps_entry(k.close,k.high,k.low,k.vol)
                    extra.update(lps=int(sig["is_lps"]),lps_level=sig.get("level"),
                                 days_since_sos=sig.get("days_since_sos"))
                if len(rows)==1 and len(k)==150:
                    scout(k,extra)
            except BAD:
                pass
        # No user portfolios or theme DB. The missing dimension never gets a vote.
        fin = {"roe":m.get("roe"),"yoy":m.get("netprofit_yoy")}
        record = {"ts_code":code,"inst_net_yi":m.get("inst_net_yi")}
        try:
            hit = resonance.score_resonance([record],{code:lv},{code:fin})[0]
            extra.update(confirmed_dims=hit["resonance"],observed_dims=sum([
                bool(lv and lv.get("position")),m.get("inst_net_yi") is not None,None not in fin.values()]))
        except BAD:
            pass
        row["depth"] = {k:v if wire.finite(v) else None for k,v in extra.items()}


def read(cache,now,day,args,*,historical_end=None):
    wire.encode(args)
    _require(args["kind"]=="diagnose")
    days,versions = v3_series.calendar(cache,now,historical_end)
    _require(days[-1]==day and len(days)>=20)
    a = Archive(cache,now,days)
    resolved,rows,total = factors(a,args["symbols"])
    if rows:
        financial(a,rows)
        bull(a,rows)
    # Even an unvisited page must not pick up a replacement adjustment file.
    if len(rows)>args["limit"]:
        for date in reversed(a.days[-150:]):
            for folder in ("tushare_daily","tushare_adj_factor"):
                try:
                    a.watch(cache/folder/(date+".parquet"),date,4<<20)
                except BAD:
                    # Missing optional partitions break only that support history.
                    continue
    # Bind ranking and selection to every contributing source before slicing.
    revision = sha256(repr((versions,sorted(a.versions.items()))).encode()).hexdigest()[:24]
    token = wire.tag(args,day,revision)
    _require(not args["cursor"] or args["cursor"].endswith("."+token))
    sort,chosen = args["sort_by"],args["strategy"]
    direction = 1 if args["ascending"] else -1
    ordered,unknown = [],0
    for code,r in rows.items():
        r["score"],r["depth"]=quality(r),{}
        hit = True if chosen=="all" else r["checks"].get(chosen)
        score = r["score"].count("1") if sort=="score" else r["m"].get(sort)
        if hit is None:
            unknown+=1
        elif hit:
            ordered.append(((score is None,direction*(score or 0),code),code))
    ordered.sort()
    start = int(args["cursor"].split(".")[0]) if args["cursor"] else 0
    _require(not start or start<len(ordered))
    page = [c for _,c in ordered[start:start+args["limit"]]]
    detail(a,page,rows)
    output = []
    for code in page:
        r=rows[code]
        output.append([code,r["name"],r["industry"],[r["m"].get(k) for k in wire.METRICS],
                       flags(r["checks"].get(k) for k in wire.CHECKS),r["score"],
                       [r["depth"].get(k) for k in wire.DEPTH]])
    v3_series.checked_calendar(versions)
    _require(time.monotonic() < a.deadline)
    times={}
    for path,v in a.versions.items():
        s=datetime.fromtimestamp(v[3]/1e9,SHANGHAI).isoformat()
        times[path.parent.name]=max(times.get(path.parent.name,""),s)
    supplement = [[code,rows[code]["orders"],rows[code].get("setup")] for code in page]
    result=dict(resolved=resolved,rows=output,supplement=supplement,revision=revision,id=token,unknown=unknown,
                matched=len(ordered),universe=total,times=times)
    _require(len(json.dumps(result,allow_nan=False).encode())<61000)
    wire.projection(result,args,day)
    return result,a.check()


def mount(router, read_slot, run, permitted):
    from fastapi import HTTPException, Request
    from fastapi.responses import JSONResponse

    @router.get("/v3/signals")
    async def signals(request: Request):
        raw = request.headers.getlist(wire.HEADER)
        if len(raw)!=1 or request.scope["query_string"]:
            raise HTTPException(422,"Expected a single study")
        try:
            args = wire.decode(raw[0])
            grants = wire.required(args)
        except (TypeError,KeyError,ValueError,RecursionError):
            raise HTTPException(422,"Invalid selection") from None
        if not grants<=permitted():
            raise HTTPException(403,"Scope disabled")
        data = await read_slot(run,"signals",args,grants)
        if not grants<=permitted():
            raise HTTPException(403,"Scope changed")
        return JSONResponse(data,headers={"Cache-Control":"private, no-store"})
