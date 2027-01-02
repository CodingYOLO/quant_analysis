"""Private close review. Exact membership, no collection, model calls or write-through."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
import math
import re
import time

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from app.web import decision_scan as scan, sector_desk as sd, sector_study as study
from app.web.close_panels import _daily
from mcp_server import v3_research as research
from mcp_server.closed_research import _require, _version


def _short(value, n=180):
    return value.strip()[:n] if isinstance(value, str) else ""


def _opinion(data, day, now):
    """A theme opinion may flag risk, but cannot stand in for a stock signal."""
    if not data:
        return None
    row = data["data"]
    llm = data.get("llm") or {}
    stamp = _short(llm.get("created_at"))
    known = sd._optional(datetime.strptime, stamp, "%Y-%m-%d %H:%M:%S")
    tier = llm.get("tier_llm")
    if not (known and known.strftime("%Y%m%d") == day and known.hour >= 15
            and known <= now.replace(tzinfo=None) and tier in ("avoid", "watch", "buy")):
        tier = None
    return dict(heat=research.number(row.get("heat_score")), count=research.number(row.get("sample_count")),
                tier=tier, stamp=stamp if tier else None, version=data["version"],
                reason=_short(llm.get("reason")) if tier else "",
                **{k:[_short(s, 96) for s in llm.get(k, [])[:3] if _short(s)] if tier else []
                   for k in ("enter_conditions","falsify_conditions","news_evidence")})


def _bars(a, day, symbols):
    fields = ["open","high","low","close","vol"]
    prices = _daily(a, "tushare_daily", day, fields)
    factors = _daily(a, "tushare_adj_factor", day, ["adj_factor"])
    return np.concatenate([scan.price_grid(prices, symbols, day, fields),
                           scan.price_grid(factors, symbols, day, ["adj_factor"])])


def _technicals(data):
    """One stock, 21 chronological adjusted OHLCV rows. No future resistance."""
    if not np.isfinite(data).all():
        return {}
    o,h,l,c,v,adj = data.T
    level, fast = c[-6:-1].mean(), c[-5:].mean()
    slow, prev = c[-20:].mean(), c[:-1].mean()
    ratio = float(v[-1]/v[-6:-1].mean()) if np.all(adj[-6:] == adj[-1]) else None
    touched = l[-1] <= level+1e-9
    recovered = touched and c[-1] >= level-1e-9 and c[-1] >= fast-1e-9
    ref = {"mode":"趋势回踩","level":float(level),
           "test":"已收回" if recovered else "回踩待收回" if touched else "尚未回踩"}
    study._grade([ref], None, ratio, c[-1] >= o[-1])
    return dict(level=float(level), guard=ref["guard"], ma5=float(fast), ma20=float(slow),
                trend=bool(fast > slow+1e-9 and slow > prev+1e-9 and c[-1] >= slow),
                low=float(l[-1]), high20=float(max(h[:-1])), volume=ratio, test=ref["test"],
                ret5=float(100*(c[-1]/c[-6]-1)),
                amplitude=float(np.median((h[1:]-l[1:])/c[:-1])*100))


def _classify(s, market, board, tier):
    """Hard exclusions, missing evidence, opposing evidence, then setup. No point scores."""
    risks, missing, wait = [], [], []
    label = (s["name"] or "").strip().upper()
    if not label:
        missing.append("缺同日名称，无法排除风险标记")
    elif label.startswith(("ST","*ST","SST","S*ST","退市")) or label.endswith("退"):
        risks.append("风险警示或退市标记")
    if not s.get("level"):
        missing.append("缺连续 21 日价量或复权因子")
    else:
        if s["price"] < s["guard"]:
            risks.append("收盘跌破昨日 MA5 的 99%")
        if s["price"] < s["ma20"]:
            risks.append("收盘跌破 MA20")
        if s["volume"] is None:
            missing.append("近六日复权变化，量比不可比")
        if not s["trend"]:
            wait.append("等 MA5 高于上行的 MA20")
        if s["price"] > s["level"]*1.03:
            wait.append("偏离昨日 MA5 超过 3%，等回踩")
        if s["test"] != "缩量收回":
            wait.append(s["test"]+"，等缩量收回并收阳或平盘")
        if s["high20"] <= s["price"]:
            wait.append("前高已到，重新评估上方空间")
        elif s["high20"]-s["price"] < s["price"]-s["guard"]:
            wait.append("距前高的空间小于距失效位的距离")
    if s["five"] is None:
        missing.append("缺连续五日大单")
    elif s["prior"] <= 0 or s["net"] <= 0 or s["positive"] < 3:
        wait.append("等前四日合计及今日均净流入，五日内至少三日为正")
    if not market:
        wait.append("市场上涨未过半")
    if board["positive"] is None:
        missing.append("板块连续资金覆盖不足九成或不足五只")
    elif s["five"] is not None and s["peers"] is None:
        missing.append("剔除本股后连续资金覆盖不足九成")
    elif not board["positive"] or s.get("peers") is False:
        wait.append("等板块普遍上涨且剔除本股后资金仍配合")
    if tier == "avoid":
        wait.append("同日模型提示主题回避，先排查反证")
    if s["amount"] < 1:
        wait.append("成交额不足 1 亿元")
    status = "排除" if risks else "待核" if missing else "等待" if wait else "优先复核"
    s.update(status=status, reasons=risks+missing+wait)


def _evaluate(rows, market, tier):
    total = len(rows)
    up = sum(s["pct"]>0 for s in rows)
    flows = [s for s in rows if s["five"] is not None]
    valid = len(flows) >= max(5, math.ceil(total*.9))
    today = math.fsum(s["net"] for s in flows) if valid else None
    prior = math.fsum(s["prior"] for s in flows) if valid else None
    board = dict(n=total, up=up, covered=len(flows), today=today, prior=prior,
                 positive=(up*2>total and today>0 and prior>0) if valid else None)
    for s in rows:
        s["peers"] = None
        if valid and s["five"] is not None and (len(flows)-1)*10 >= 9*(total-1):
            s["peers"] = (today-s["net"]>1e-10 and prior-s["prior"]>1e-10 and
                          2*(up-int(s["pct"]>0))>total-1)
        _classify(s, market["up"]*2 > market["n"], board, tier)
    ranks = ["优先复核","等待","待核","排除"]
    rows.sort(key=lambda s:(ranks.index(s["status"]), len(s["reasons"]), -s["amount"], s["code"]))
    counts = Counter(s["status"] for s in rows)
    return dict(market=market, board=board, rows=rows, counts={k:counts[k] for k in ranks})


def focus(a, prices, kind, name):
    from app.web import board_research as br
    pool, key = br._members(a, kind, name, prices)
    codes = sorted(pool)
    names = sd._optional(sd._names, a, default={})
    opinion = sd._optional(br._topics, a.root, a.now, a.day, kind, name, True)
    model = _opinion(opinion, a.day, a.now)
    money = [sd._optional(research.money, a, d) for d in a.days[-5:]]
    priceset = pa.array(codes, type=pa.large_string())
    data = np.full((21,6,len(codes)), np.nan)
    for i, d in enumerate(a.days[-21:]):
        point = sd._optional(_bars,a,d,priceset)
        if point is not None:
            data[i] = point
    anchor = data[-1,5].copy()
    for block in data:
        block[:,~scan.adjusted(block,anchor)] = np.nan
    rows = []
    for i, code in enumerate(codes):
        price, pct, amount = prices[code]
        technical = _technicals(data[:,:,i]) if abs(data[-1,3,i]-price)<.005 else {}
        series = [float(t[code]) if t is not None and code in t.index else None for t in money]
        complete = None not in series
        rows.append(dict(code=code, name=names.get(code), price=price, pct=pct, amount=amount/1e5,
                        net=series[-1], five=math.fsum(series) if complete else None,
                        prior=math.fsum(series[:-1]) if complete else None,
                        positive=sum(v>0 for v in series) if complete else None, **technical))
    if model and str(sd._optional(sd.brief._stamp, a.root/"theme_heat.db", default=(None,)*4)[3]) != model["version"]:
        model = None
    market = dict(up=sum(v[1]>0 for v in prices.values()), n=len(prices))
    source = "申万二级" if kind=="industry" else a.member_origins.get(name,"同周概念")
    return dict(pool=key, model=model, source=source, name=name, kind=kind,
                **_evaluate(rows, market, model and model["tier"]))



def _evidence_path(root, folder, key, now, bound=4<<20):
    path = root/folder/(key+".parquet")
    _require(not root.is_symlink())
    version = _version(path, bound)
    _require(version[3] <= now.timestamp()*1e9)
    return path, version


def _rows(path, cols, max_rows):
    with pq.ParquetFile(path) as pf:
        _require(pf.metadata.num_rows <= max_rows and pf.num_row_groups <= 32 and
                 sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) <= 12<<20)
        return pf.read(columns=cols, use_threads=False).to_pylist()


def _headlines(a, layers, names):
    """Only a dated title matching a full issuer name. A mention is not causation."""
    path, version = _evidence_path(a.root, "ak_cls_news", a.day, a.now)
    titles = _rows(path, ["发布时间","标题","来源"], 5000)
    terms = {}
    for title, codes in layers:
        for code in codes:
            term = names.get(code)
            if term and len(term)>=3:
                terms.setdefault(term,set()).add(title)
    out = {}
    for row in titles:
        text = _short(row["标题"], 512)
        when = sd._optional(datetime.fromisoformat, str(row["发布时间"]))
        if not (when and text):
            continue
        when = when.astimezone(research.SHANGHAI) if when.tzinfo else when.replace(tzinfo=research.SHANGHAI)
        if when.strftime("%Y%m%d") != a.day or when > a.now:
            continue
        match = sorted({k for token, groups in terms.items() if token in text for k in groups})
        if match:
            out[text] = dict(title=text[:110]+("…" if len(text)>110 else ""), layers=match,
                             stamp=when.isoformat(timespec="minutes"),
                             source=_short(row["来源"],32) or "站内要闻归档",
                             after=when.hour>=15)
    _require(version == _version(path, 4<<20))
    return sorted(out.values(), key=lambda x:x["stamp"], reverse=True)[:6]


def layer_detail(parts, total):
    valid = len(parts) >= max(1,math.ceil(total*.9))
    covered = [s for s in parts if s["five"] is not None and s["net"] is not None]
    full = valid and len(covered)==len(parts)
    five = math.fsum(s["five"] for s in covered) if full else None
    prior = math.fsum(s["five"]-s["net"] for s in covered) if full else None
    today = math.fsum(s["net"] for s in covered) if full else None
    lifted = sum(s["pct"]>0 for s in parts)*2>len(parts)
    positive = sum(s["net"]>0 for s in covered)
    without = today-max(s["net"] for s in covered) if full and len(parts)>1 else None
    if not valid:
        status = "价格覆盖不足"
    elif not full:
        status = "资金待核"
    elif len(parts)<3:
        status = "样本偏少"
    elif today>0 and without<=0:
        status = "净额依赖单股"
    elif today>0 and prior>0 and lifted and positive*2>len(parts):
        status = "量价配合"
    elif today<=0 and lifted:
        status = "上涨但资金未配合"
    elif today>0 and prior<=0:
        status = "今日转强待续"
    else:
        status = "分歧观察"
    return dict(five=five, prior=prior, today=today, without=without, coverage=len(covered),
                status=status, positive=positive if full else None)


def _ymd(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{8}", value):
        return None
    return value if sd._optional(datetime.strptime,value,"%Y%m%d") else None


# Limited, per-security point-in-time snapshots. Never infer completeness or aggregate
# cumulative programme announcements. No holder names are returned to the client.
KIND = {
    "holder":("tushare_holdertrade",["holder_name","in_de","change_vol","avg_price"]),
    "repurchase":("tushare_repurchase",["end_date","proc","amount"]),
    "release":("tushare_share_float",["float_date","float_share","holder_name","share_type"]),
}


def _amount(x):
    return float(x) if research.number(x) is not None and x>0 else None


def _read_events(path, code, key, start, day, horizon):
    fields = ["ts_code","ann_date",*KIND[key][1]]
    data = _rows(path, fields, 5000)
    clean = []
    seen = set()
    rejected = repeated = 0
    for r in data:
        ann = _ymd(r["ann_date"])
        _require(r["ts_code"] == code)
        if not ann or ann>day:
            rejected += 1
            continue
        if key!="release" and ann<start:
            continue
        fingerprint = tuple(str(r[k]) for k in fields)
        if fingerprint in seen:
            repeated += 1
            continue
        seen.add(fingerprint)
        event = dict(code=code, ann=ann, day=ann, kind=key, volume=None, amount=None)
        if key=="holder":
            vol = r["change_vol"]
            if r["in_de"] not in ("IN","DE") or research.number(vol) is None or not vol:
                rejected += 1
                continue
            price = _amount(r["avg_price"])
            event.update(status="增持" if r["in_de"]=="IN" else "减持", volume=abs(vol)/1e4,
                         amount=abs(vol)*price/1e8 if price else None)
        elif key=="repurchase":
            stage = _short(r["proc"], 20)
            end = _ymd(r["end_date"])
            if not stage or (end and end>day):
                rejected += 1
                continue
            actual = stage in ("完成","实施","实施中") and _amount(r["amount"])
            event.update(status=stage, amount=actual/1e8 if actual else None, end=end)
        else:
            date = _ymd(r["float_date"])
            vol = _amount(r["float_share"])
            if not date or not vol:
                rejected += 1
                continue
            if not start<=date<=horizon:
                continue
            event.update(status="未来计划" if date>day else "区间计划", day=date, volume=vol/1e4)
        clean.append(event)
    return clean, rejected, repeated


def events(root, day, span, now):
    """Only examine the named day's partition. Do not infer missing disclosures are zero."""
    _require(span in (7,30,90) and _ymd(day) and not root.is_symlink())
    end = datetime.strptime(day,"%Y%m%d")
    start = (end-timedelta(days=span-1)).strftime("%Y%m%d")
    horizon = (end+timedelta(days=30)).strftime("%Y%m%d")
    deadline = time.monotonic()+1.6
    result, versions = {}, {}
    size = 0
    for key,(folder,_) in KIND.items():
        parent = root/folder
        _require(not parent.is_symlink())
        paths = sorted(parent.glob("*_"+day+".parquet"))
        _require(len(paths)<=200 and time.monotonic()<deadline)
        rows = []
        checked = rejected = repeated = 0
        for path in paths:
            _require(time.monotonic()<deadline)
            code = path.stem.split("_")[0]
            if not sd.CODE.fullmatch(code) or path.stem!=code+"_"+day:
                continue
            v = sd._optional(_evidence_path, root, folder, path.stem, now, 1<<20)
            if not v:
                continue
            size += v[1][2]
            _require(size < 32<<20)
            versions[path] = v[1]
            x = sd._optional(_read_events, path, code, key, start, day, horizon)
            if x is None:
                continue
            checked += 1
            rows.extend(x[0])
            rejected += x[1]
            repeated += x[2]
            _require(len(rows)<=5000)
        rows.sort(key=lambda r:(r["day"],r["ann"],r["code"]), reverse=key!="release")
        result[key] = dict(files=len(paths), checked=checked, invalid=rejected, duplicates=repeated, rows=rows)
    _require(time.monotonic()<deadline and all(_version(p,1<<20)==v for p,v in versions.items()))
    return dict(start=start,horizon=horizon,groups=result)
