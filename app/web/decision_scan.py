"""Bounded screen of a closed trading day. All requests run under sector_desk.BUSY.

One in-process snapshot, no jobs, external services or private fields. Read one
partition for the entire universe, then filter, rank and finally paginate.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import math
import time

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from app.factors.core import ma
from app.strategy import desk_chan
from app.strategy.desk_structure import Structure
from app.web import sector_desk as sd, sector_study as ss
from mcp_server import v3_history, v3_research as research, v33_diagnosis as diag
from mcp_server.closed_research import _require, _version

MODES = ("缩量收回", "年线金叉", "趋势回踩", "平台突破", "二买三买", "资金潜伏", "相对抗跌")
_snapshot = None


def price_grid(table, symbols, day, fields):
    """Align in Arrow before converting numeric columns. Never forward-fill gaps."""
    keys = table["ts_code"]
    _require(not keys.null_count and pc.count_distinct(keys).as_py()==len(keys))
    dates = table["trade_date"]
    _require(not dates.null_count and pc.all(pc.equal(dates, day)).as_py())
    take = pc.index_in(symbols, value_set=keys)
    return np.array([pc.take(table[f], take).to_numpy(zero_copy_only=False) for f in fields], dtype=float)


def adjusted(row, anchor):
    # Same 3-decimal convention as kline_loader.apply_qfq. Missing bars break the suffix.
    o,h,l,c,v,f = row
    good = (np.isfinite(row).all(axis=0) & (l>0) & (v>0) & (f>0) & (anchor>0)
            & (l<=np.minimum(o,c)) & (h>=np.maximum(o,c)))
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        row[:4] = (row[:4]*(f/anchor)).round(3)
    good &= np.isfinite(row).all(axis=0) & (l>0)
    row[:,~good] = np.nan
    return good


def _crosses(short, annual):
    # Last MA5 cross in the 20 sessions ending yesterday (chat_research._cross).
    gap = np.round(short[-22:-1]-annual[-22:-1],10)
    events = ((gap[:-1]<=0) & (gap[1:]>0))[::-1]
    return np.where(events.any(axis=0), events.argmax(axis=0), -1)


def _recent(code, times, matrix, now):
    # _chan's independent last-90-day adjustment has the same closing anchor.
    basis = (code, "daily", "qfq", times[-1])
    state = Structure(times,basis)
    stamp = int(now.timestamp())
    for ts,(o,h,l,c,v,f) in zip(times,matrix.tolist(),strict=True):
        state.feed(ts, as_of=stamp,basis=basis,high=h,low=l,open_=o,close=c,
                   volume=v,volume_basis=f)
    return ss._recent_notice(desk_chan.analyze(state),times[-5])


def _ref(row, mode):
    options = [ref for ref in row["refs"] if ref["mode"]==mode or
               (mode=="缩量收回" and ref["test"]==mode)]
    return next(iter(options),None)


def _rank(row, mode):
    ref = _ref(row,mode)
    test = ref["test"] if ref else None
    order = {"缩量收回":0, "收回待确认":1, "结构候选":2, "回踩待收回":3, "尚未回踩":4}
    net = row["net5"]
    flow = 2 if net is None else (0 if net>0 else 1)
    return order.get(test,5),flow,-row["amount"],row["code"]


class Tape:
    def __init__(self, root, now, day):
        self.root, self.day, self.born = root,day,time.monotonic()
        try:
            days, versions = sd.calendar(root,now,day)
        except (ValueError,FileNotFoundError):
            days, versions = sd._sessions(root,now,day)
        _require(days[-1]==day and len(days)>=22)
        self.days = days[-271:]
        a = research.Archive(root,now,self.days)
        a.versions.update(versions)
        self.prices = sd._prices(a)
        self.codes = sorted(self.prices)
        self.index = {c:i for i,c in enumerate(self.codes)}
        self.market = math.fsum(p[1] for p in self.prices.values())/len(self.codes)
        self.groups = sd._optional(sd._industry_map,a,default={})
        self.industry = {c:n for n,group in self.groups.items() for c in group}
        self.names = sd._optional(sd._names,a,default={})
        self.flows = []
        self.absent = set()
        for d in reversed(self.days[-5:]):
            path = root/"tushare_moneyflow"/(d+".parquet")
            v = sd._optional(research.money,a,d)
            if v is None and not path.exists():
                self.absent.add(path)
            self.flows.append({} if v is None else v.to_dict())
        self.versions = a.versions
        self.checked = a.check()
        self.n = len(self.codes)
        self.data = np.full((len(self.days),6,self.n),np.nan)
        self.valid = np.ones(self.n,dtype=bool)
        self.count = np.zeros(self.n,dtype=int)
        self.read = 0
        self.concept = None
        self.size = [0,0]
        self.rows = {}
        self.complete = False
        self.chan_done = set()
        self.times = [int(datetime.strptime(d,"%Y%m%d").replace(
            hour=15,tzinfo=research.SHANGHAI).timestamp()) for d in self.days]

    def current(self):
        try:
            return (time.monotonic()-self.born<600 and
                    all(not p.exists() for p in self.absent) and
                    all(_version(p,32<<20)==v for p,v in self.versions.items()))
        except sd.BAD:
            return False

    def advance(self, now):
        """Yield between bounded chunks so one browser can't monopolize the web process."""
        if self.complete:
            return
        end = len(self.days)-self.read
        block = self.days[max(0,end-72):end]
        a = research.Archive(self.root,now,block)
        symbols = pa.array(self.codes,type=pa.large_string())
        for day,pair in v3_history._date_pairs(a):
            _require(day==self.days[-self.read-1] and time.monotonic()<a.deadline)
            raw = []
            for j,(path,fields) in enumerate(pair):
                self.size[j] += a.versions[path][2]
                _require(self.size[j]<=192<<20)
                try:
                    table = diag.bounded(path,["ts_code","trade_date",*fields],16<<20,minimum=1)
                    raw.append(price_grid(table,symbols,day,fields))
                except sd.BAD:
                    raw = []
                    break
            if not raw:
                break
            row = np.concatenate(raw)
            if self.read==0:
                self.valid &= np.abs(row[3]-[self.prices[c][0] for c in self.codes])<.005
            self.valid &= adjusted(row, row[5] if not self.read else self.data[-1,5])
            row[:,~self.valid] = np.nan
            self.count += self.valid
            self.read += 1
            self.data[-self.read] = row
        _require(all(self.versions.get(p,v)==v for p,v in a.versions.items()))
        self.versions.update(a.versions)
        if self.read < len(self.days)-end+len(block):
            # A hole ends every suffix. Check for a late file on subsequent requests.
            for folder in ("tushare_daily","tushare_adj_factor"):
                p = self.root/folder/(self.days[-self.read-1]+".parquet")
                if not p.exists():
                    self.absent.add(p)
        elif self.read<len(self.days):
            return
        _require(self.read>=1)
        self._classify()
        self.complete = True
        self.checked = max(datetime.fromtimestamp(v[3]/1e9,research.SHANGHAI)
                           for v in self.versions.values()).isoformat()
        self.revision = hashlib.sha256(repr(sorted(self.versions.items())).encode()).hexdigest()[:24]

    def _classify(self):
        o,h,l,c,v,f = self.data.transpose(1,0,2)
        close = pd.DataFrame(c)
        av = {n:ma(close,n).to_numpy() for n in (5,10,20,60,250)}
        cross = _crosses(av[5],av[250])
        for i,code in enumerate(self.codes):
            size = int(self.count[i])
            if size<22:
                continue
            price,pct,amount = self.prices[code]
            net = self.flows[0].get(code)
            net5 = ss._flow_total(self.flows,code,5)
            hit,missing,refs = ss._patterns(
                self.days[-size:], c[-size:,i],l[-size:,i],h[-size:,i],
                {n:values[-size:,i] for n,values in av.items()},
                int(cross[i]) if cross[i]>=0 else None, pct,self.market,net,net5)
            volume = float(v[-1,i]/v[-6:-1,i].mean()) if np.all(f[-6:,i]==f[-1,i]) else None
            ss._grade(refs,None,volume,c[-1,i]>=o[-1,i])
            self.rows[code] = dict(code=code,name=self.names.get(code),amount=amount,
                industry=self.industry.get(code),close=price,pct=pct,net=net,net5=net5,
                hits=hit,missing=missing,refs=refs,volume=volume,bars=size,
                ma20=float(av[20][-1,i]),ret5=float(100*(c[-1,i]/c[-6,i]-1)))

    def chan(self, pool, now):
        until = time.monotonic()+.55
        for code in sorted(pool-self.chan_done):
            i = self.index[code]
            size = min(int(self.count[i]),90)
            row = self.rows.get(code)
            if row:
                try:
                    _require(size>=60)
                    result = _recent(code,self.times[-size:],self.data[-size:,:,i],now)
                    if result:
                        row["hits"].append("二买三买")
                        row["refs"].append(ss._chan_ref(result))
                except sd.BAD:
                    row["missing"].append("二买三买")
            self.chan_done.add(code)
            if time.monotonic()>=until:
                break
        return len(pool.intersection(self.chan_done))

    def scope(self, kind, name, pool_id, now):
        if kind=="market":
            _require(not name and not pool_id)
            return set(self.codes), self.n
        _require(kind in ("industry","concept") and len(name)<=80 and research.label(name))
        if kind=="industry":
            source = self.groups
        else:
            if self.concept and self.concept[0]==name:
                _, source, a = self.concept
                try:
                    a.check()
                except sd.BAD:
                    self.concept = None
                    raise
            else:
                a = research.Archive(self.root,now,self.days)
                source = research.members(a,[name])
                a.check()
                self.concept = (name,source,a)
        group = source.get(name,set())
        pool = group.intersection(self.prices)
        _require(len(pool)>=max(5,.9*len(group)) and sd._pool_id(pool,self.prices)==pool_id)
        return pool,len(group)

    def page(self, pool, mode, page):
        matches = []
        eligible = partial = 0
        for code in pool:
            row = self.rows.get(code)
            if not row or mode in row["missing"]:
                continue
            ref = _ref(row,mode)
            if mode=="缩量收回":
                missing = sum(m in row["missing"] for m in MODES[1:4])
                if row["volume"] is None or missing == 3:
                    continue
                partial += int(missing>0)
            eligible += 1
            if mode=="缩量收回" and not ref:
                continue
            if mode!="缩量收回" and mode not in row["hits"]:
                continue
            if ref and ref["test"]=="结构失守":
                continue
            matches.append(row)
        matches.sort(key=lambda r:_rank(r,mode))
        offset = page*ss.PAGE
        _require(page==0 or offset<len(matches))
        items = []
        for r in matches[offset:offset+ss.PAGE]:
            items.append({k:r[k] for k in ("code","name","industry","close","pct","net","net5","volume","ret5")}
                         | {"ref":_ref(r,mode)})
        return dict(eligible=eligible,partial=partial,total=len(matches),page=page,items=items,size=ss.PAGE)


def scan(root, now, day, query):
    global _snapshot
    mode = query.get("mode",MODES[0])
    page = query.get("page","0")
    kind,name,pool_id = (query.get(k,default) for k,default in
                         (("kind","market"),("name",""),("pool","")))
    _require(mode in MODES and page.isascii() and page.isdigit() and len(page)<=3)
    previous = query.get("revision")
    if previous:
        _require(_snapshot is not None and _snapshot.day==day and _snapshot.root==root and _snapshot.current())
    if not _snapshot or _snapshot.root!=root or _snapshot.day!=day or not _snapshot.current():
        _snapshot = None
        _snapshot = Tape(root,now,day)
    t = _snapshot
    try:
        t.advance(now)
        _require(t.current())
    except Exception:
        _snapshot = None
        raise
    if not t.complete:
        return dict(pending=True,stage="配对日线与复权因子",done=t.read,count=len(t.days))
    pool,mapped = t.scope(kind,name,pool_id,now)
    version = sorted(t.concept[2].versions.items()) if kind=="concept" else None
    stamp = hashlib.sha256(repr((t.revision,kind,name,pool_id,mode,version)).encode()).hexdigest()[:24]
    _require((not previous and int(page)==0) or previous==stamp)
    if mode=="二买三买":
        done = t.chan(pool,now)
        if done<len(pool):
            return dict(pending=True,stage="复核日线结构",done=done,count=len(pool),revision=stamp)
    data = t.page(pool,mode,int(page))
    _require(t.current())
    if kind=="concept":
        t.concept[2].check()
    return dict(data,day=day,revision=stamp,version=t.revision,mode=mode,kind=kind,name=name,updated=t.checked,
                pool=len(pool),mapped=mapped,history=t.read)
