"""Volatile L1 windows from the existing scanner. Never subscribe, schedule or persist."""
from collections import deque
from datetime import datetime
import json
import threading

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from mcp_server import v3_signal_contract as wire, v33_diagnosis as closed
from mcp_server.p0_preview import SHANGHAI
from mcp_server.v3_research import Archive, _require, BAD

# 64 frames x 10k symbols x 7 float64 < 35 MiB. One shared code index per run.
_TS, _PRICE, _PREV, _AMT, _IN, _OUT, _VOL = range(7)
_KEYS = "ts price prev_close amount inner outer vol".split()
_TECH = ("close industry ma20 high20 above_ma20 rps120 ret20 rsi_g13 rsi_l13 "
         "first_surge_setup limit_ups_60d act_rank is_st pb debt_to_assets netprofit_yoy "
         "goodwill_ratio big_cash_debt recv_inv_bloat").split()
_LOCK = threading.Lock()
_RING = deque(maxlen=64)
_permission = None


def install(permitted):
    global _permission
    _permission = permitted
    clear()


def clear():
    with _LOCK:
        _RING.clear()


def live_rows(hub):
    from app.config import get_settings
    _require(not get_settings().fullpush_demo and hub._CLIENT and hub._CLIENT.running)
    snap = hub.snapshot()
    rows, external = snap.read_l1()
    status = snap.read_status()
    now = datetime.now(SHANGHAI)
    _require(status["source"]=="全推" and 0<=now.timestamp()-status["fullpush_at"]<=15
             and hub.is_live() and len(rows)<=30000)
    return rows, external, now


def vector(rows, external, now, codes):
    tick = now.timestamp()
    start = wire.session_start(now)
    raw = []
    for code in codes:
        r = rows.get(code)
        if code in external or not isinstance(r,dict) or r.get("ts_code")!=code:
            raw.append((np.nan,)*7)
            continue
        raw.append(tuple(x if type(x) in (float,int) and abs(x)<1e16 else np.nan
                         for x in (r.get(k) for k in _KEYS)))
    v = np.array(raw,dtype=np.float64)
    ts,p,prev,amt,i,o,vol = v.T
    ok = (ts>=max(tick-75,start)) & (ts<=tick) & (p>0) & (prev>0) & (amt>0) & (vol>0)
    v[~ok,:] = np.nan
    # Parser coerces missing to zero. Avoid treating one-sided missing counters as flows.
    v[~((i>0)&(o>0)),_IN:_OUT+1] = np.nan
    v.setflags(write=False)
    return v


def record(rows, external, now, eligible):
    ts,session = now.timestamp(),wire.session_start(now)
    with _LOCK:
        prior = _RING[-1] if _RING else None
        if prior and (prior[0]<session or not 0<ts-prior[0]<=75):
            _RING.clear()
            prior = None
        if prior and ts-prior[0]<29:
            return
    codes = prior[1] if prior else tuple(sorted(code for code in rows if eligible(code)))
    _require(0<len(codes)<=10000)
    data = vector(rows,external,now,codes)
    _require(np.isfinite(data[:,_PRICE]).any())
    with _LOCK:
        if (_RING[-1] if _RING else None) is prior:
            _RING.append((ts,codes,data))


def capture():
    """Never propagate an optional analysis failure into the website scanner."""
    try:
        if _permission is None or not wire.LIVE<=_permission():
            clear()
            return
        from app.strategy import realtime_hub as hub
        record(*live_rows(hub),hub._is_a_stock)
    except Exception:
        clear()


def technical(cache, now, day):
    a = Archive(cache,now,[day])
    path = cache/"factor_table"/(day+"_v45.parquet")
    for f in (path,cache/"tushare_daily"/(day+".parquet")):
        a.watch(f,day,32<<20)
        closed.bounded(f,["ts_code"],96<<20)
    verified,meta = closed.load_existing_factor_cache(cache,as_of_date=now.strftime("%Y%m%d"),required_day=day)
    _require(verified is not None and meta.get("daily_cross_checked"))
    with pq.ParquetFile(path) as pf:
        keys = ["ts_code"]+[k for k in _TECH if k in pf.schema_arrow.names]
    df = closed.bounded(path,keys,96<<20).to_pandas(ignore_metadata=True).set_index("ts_code")
    _require(df.index.is_unique)
    return df,a.check()


def observations(q, t, path, benchmark):
    from app.strategy import ambush_live, divergence_radar, surge_radar, realtime_fund
    p,prev = q["price"],q["prev_close"]
    pct = 100*(p/prev-1)
    vr,turn = q.get("vol_ratio"),q.get("turnover_rate")
    vr,turn = [v if wire.finite(v) and v>0 else None for v in (vr,turn)]
    ma,high,rsi = None,None,None
    checks = {}
    if benchmark is not None:
        checks["resilient"] = benchmark<0 and pct>benchmark and pct>=0
    if t and abs((t.get("close") or 0)-prev)<0.005:
        ma,high = [t[k] if (t.get(k) or 0)>0 else None for k in ("ma20","high20")]
        if ma and path:
            prices = [x[0] for x in path]
            checks["reclaim20"] = prices[0]>ma and min(prices)<=ma and p>ma
        if high and vr:
            checks["volume_breakout"] = p>high and vr>=1.5
        if all(t.get(k) is not None for k in ("above_ma20","rps120","ret20")):
            checks["ambush_daily"] = ambush_live._daily_gate(t)[0]
        if all((t.get(k) or 0)>=0 and t.get(k) is not None for k in ("rsi_g13","rsi_l13")):
            rsi = divergence_radar.live_rsi(t,p,prev)
        safe = not realtime_fund._mine_check(t)
        if t.get("first_surge_setup") is not None and vr:
            g = surge_radar.GATES
            checks["surge"] = (safe and bool(t["first_surge_setup"]) and pct>=g["min_pct_chg"]
                              and vr>=g["min_vol_ratio"] and q["amount"]/1e8>=g["min_amount_yi"])
        if rsi is not None and all(t.get(k) is not None for k in ("act_rank","limit_ups_60d")):
            g = divergence_radar.GATES
            checks["oversold"] = (safe and t["limit_ups_60d"]>=g["limit_ups_min"] and
                                  0<t["act_rank"]<=g["act_rank_max"] and rsi<=g["rsi_max"])
    return [vr,turn,ma,high,rsi],closed.flags(checks.get(k) for k in wire.TRIGGERS)


def book(q):
    sides = []
    for side,sign in (("bid",-1),("ask",1)):
        px,vol = q.get(side+"_px"),q.get(side+"_vol")
        if not all(type(a) is list and len(a)==5 and all(wire.finite(x) and x>0 for x in a)
                   for a in (px,vol)) or any((b-a)*sign<=0 for a,b in zip(px,px[1:])):
            return None
        sides.extend((px,vol))
    return sides if sides[0][0]<sides[2][0] else None


def recent(now,minutes):
    ts = now.timestamp()
    target = ts-minutes*60
    start = wire.session_start(now)
    with _LOCK:
        frames = [f for f in _RING if start<=f[0]<ts-1]
    if not frames or ts-frames[-1][0]>75:
        return []
    i = min(range(len(frames)),key=lambda j:abs(frames[j][0]-target))
    if abs(frames[i][0]-target)>20:
        return []
    return frames[i:]


def research(rows,external,now,args,df,modified,eligible):
    from app.strategy.realtime_fund import active_net_yi, trajectory_label
    from mcp_server.v3_series import trajectory
    frames = recent(now,args["minutes"])
    codes = frames[0][1] if frames else tuple(sorted(c for c in rows if eligible(c)))
    _require(0<len(codes)<=10000)
    current = vector(rows,external,now,codes)
    frames.append((now.timestamp(),codes,current))
    stamps = [f[0] for f in frames]
    mat = np.stack([f[2] for f in frames])
    # Same names and cumulative counters at every point. No backfill across a gap.
    ts,p,prev,amt,inn,out,vol = np.moveaxis(mat,2,0)
    paired = (np.isfinite(p).all(0) & (prev==prev[0]).all(0) & (np.diff(ts,axis=0)>=0).all(0)
              & (np.diff(amt,axis=0)>=0).all(0) & (np.diff(vol,axis=0)>=0).all(0))
    # Repeated equal timestamps can only carry identical observations.
    if len(frames)>1:
        same = ts[1:]==ts[:-1]
        for column in (p,amt,vol):
            paired &= ~np.any(same & (np.diff(column,axis=0)!=0),axis=0)
    cash = (paired & np.isfinite(inn).all(0) & np.isfinite(out).all(0) &
            (np.diff(inn,axis=0)>=0).all(0) & (np.diff(out,axis=0)>=0).all(0))
    if len(frames)>1:
        for column in (inn,out):
            cash &= ~np.any(same & (np.diff(column,axis=0)!=0),axis=0)
    valid = np.isfinite(current[:,_PRICE])
    market,distribution = [],[]
    benchmark = None
    if paired.any():
        changes = np.round((p[:,paired]/prev[:,paired]-1)*100,8)
        benchmark = round(float(changes[-1].mean()),5)
        for delta,values in zip(changes,amt[:,paired]):
            counts = [int((delta<=-5).sum()),int(((delta>-5)&(delta<=-2)).sum()),
                      int(((delta>-2)&(delta<0)).sum()),int((delta==0).sum()),
                      int(((delta>0)&(delta<2)).sum()),int(((delta>=2)&(delta<5)).sum()),
                      int((delta>=5).sum())]
            distribution.append(counts)
            market.append([int((delta>0).sum()),int((delta<0).sum()),round(float(delta.mean()),5),
                           round(float(values.sum()/1e8),5)])
    mapping = df.industry.to_dict() if "industry" in df else {}
    watched = {mapping[c] for c in args['symbols'] if type(mapping.get(c)) is str}
    groups = {}
    for j,c in enumerate(codes):
        label = mapping.get(c)
        if type(label) is str and wire.studies.LABEL.fullmatch(label) and label in watched:
            groups.setdefault(label,[]).append(j)
    sectors = []
    for label,indices in groups.items():
        cols = [i for i in indices if cash[i]]
        # Retain the existing V3 rotation minimum. Never proxy a one-stock group.
        if len(cols)<3:
            continue
        # Match realtime_fund.active_net_yi per name before summation.
        line = [round(sum(float(active_net_yi(i,o,v)) for i,o,v in zip(inn[j,cols],out[j,cols],p[j,cols])),4)
                for j in range(len(frames))]
        price = np.round((p[:,cols]/prev[:,cols]-1).mean(1)*100,5).tolist()
        up_counts = (p[:,cols]>prev[:,cols]).sum(1).tolist()
        coverage = int(df.industry.eq(label).sum())
        track = trajectory([x-line[0] for x in line]) if len(line)>1 else {}
        sectors.append([label,len(cols),coverage,price,line,[track.get(k) for k in wire.FLOW_STATS],
                        trajectory_label(line)["key"],up_counts])
    selected = []
    md = df.loc[df.index.isin(args["symbols"])].to_dict("index")
    positions = {c:j for j,c in enumerate(codes)}
    for c in args["symbols"]:
        j = positions.get(c)
        if j is None or not valid[j]:
            selected.append(None)
            continue
        try:
            q = rows[c]
            t = {k:v for k,v in md.get(c,{}).items() if pd.notna(v)}
            path = []
            if paired[j] and len(frames)>1:
                path = [[a,active_net_yi(i,o,a) if cash[j] else None,round(m/1e8,6)]
                        for _,a,_,m,i,o,_ in mat[:,j,:].tolist()]
            # No float32 truncation of quote times or cumulative counters.
            live = current[j].tolist()
            live = [x if wire.finite(x) else None for x in live]
            hints,flags = observations(q,t,path,benchmark)
            industry = t.get("industry")
            selected.append([live,book(q),hints,flags,path,industry if industry in groups else ""])
        except BAD:
            selected.append(None)
    result = dict(symbols=args['symbols'],ts=stamps,valid=int(valid.sum()),observed=len(codes),paired=int(paired.sum()),
                  sectors=sectors,rows=selected,market=market,distribution=distribution,modified=modified)
    _require(len(json.dumps(result,allow_nan=False).encode())<61000)
    return result


def read(cache,now,day,args):
    from app.strategy import realtime_hub as hub
    wire.encode(args)
    wire.session_start(now)
    rows,external,stamp = live_rows(hub)
    # A concurrent tick can postdate the caller's timestamp. Never treat it as earlier.
    _require(wire.session_start(stamp)==wire.session_start(now))
    try:
        df,modified = technical(cache,now,day)
    except BAD:
        df,modified = pd.DataFrame(),None
    result=research(rows,external,now,args,df,modified,hub._is_a_stock)
    _require(hub.is_live() and hub.snapshot().read_status()["source"]=="全推")
    return result,now.isoformat()
