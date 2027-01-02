"""On-demand, date-locked studies for one sector. No acquisition, writes or LLM."""
from __future__ import annotations

from datetime import datetime
import math
import re
import time

import numpy as np
import pandas as pd
from fastapi.responses import JSONResponse

from app.strategy import desk_chan
from app.strategy.chat_research import _cross
from app.strategy.key_levels import build_key_levels
from app.strategy.mcp_p1_local import _validated_daily, _qfq_or_error
from app.web import sector_desk as sd
from mcp_server import v3_history, v3_research as research
from mcp_server.closed_research import _require

PAGE = 12


def _chan(code, raw, adj, now):
    # Only fully observed, still valid daily structures. Never backdate a pivot.
    days = raw.trade_date.tolist()
    study = desk_chan.daily_study(raw.assign(ts_code=code), adj.assign(ts_code=code), days, as_of=now)
    cutoff = int(datetime.strptime(days[-5], "%Y%m%d").replace(tzinfo=research.SHANGHAI).timestamp())
    return _recent_notice(study, cutoff)


def _recent_notice(study, cutoff):
    for size in ("segment", "stroke"):
        events = study[size]["notices"]
        for e in reversed(events):
            if e.label not in ("二买","三买") or e.stage!="结构候选" or e.observed < cutoff:
                continue
            if any(n.at==e.at and n.label==e.label and n.stage=="失效" for n in events):
                continue
            known = datetime.fromtimestamp(e.observed,research.SHANGHAI).strftime("%Y%m%d")
            return dict(label=e.label, level="段" if size=="segment" else "笔", day=known, guard=e.guard)
    return None


def _pullback(frame, level, *, band=None):
    """Touch yesterday's level with the actual daily range. A gap above isn't a test."""
    last = frame.iloc[-1]
    return _touch(last.low, last.high, last.close, level, band)


def _touch(low, high, close, level, band=None):
    lo, hi = band if band else (level*.99, level*1.01)
    same = low<=hi and high>=lo
    if close<lo:
        return "结构失守"
    if not same:
        return "尚未回踩"
    if close<level:
        return "回踩待收回"
    return "已收回"


def _patterns(days, close, low, high, ma, crossed, pct, market_pct, net, net5):
    """Shared scalar rules on an uninterrupted adjusted suffix, before any pagination."""
    hits, missing, refs = [], [], []

    def hit(title, level, why):
        hits.append(title)
        refs.append(dict(mode=title, level=float(level), why=why,
                         test=_touch(low[-1], high[-1], close[-1], level)))

    if len(close)<271:
        missing.append("年线金叉")
    elif crossed is not None:
        i = len(close)-2-crossed
        intervening = low[i+1:-1] <= 1.01*ma[5][i:-2]
        if (not intervening.any() and close[-2]>ma[5][-2]
                and np.all((ma[5][i:]-ma[250][i:]).round(10)>0)):
            hit("年线金叉", ma[5][-2], days[i]+" 上穿后首测前日 MA5")
    if len(close)<61:
        missing.append("趋势回踩")
    elif (ma[5][-2]>ma[10][-2]>ma[20][-2]>ma[60][-2]
          and ma[20][-2]>ma[20][-6] and close[-2]>ma[5][-2]):
        choice = 10 if low[-1] <= ma[10][-2]*1.01 else 5
        hit("趋势回踩", ma[choice][-2], f"前日均线多头 · 前日 MA{choice}")
    if len(close)<31:
        missing.append("平台突破")
    else:
        for i in range(len(close)-2,len(close)-12,-1):
            cap = high[i-20:i].max()
            if close[i]>cap and cap/low[i-20:i].min()<=1.15 and close[i:-1].min()>=cap*.99:
                hit("平台突破",cap,days[i]+" 突破此前20日箱顶")
                break
    if net5 is None or net is None:
        missing.append("资金潜伏")
    elif net5>0 and net>0 and abs(100*(close[-1]/close[-6]-1))<3:
        hits.append("资金潜伏")
    if market_pct<0 and pct>=0 and close[-1]>ma[20][-1]:
        hits.append("相对抗跌")
    return hits, missing, refs


def _chan_ref(chan):
    return dict(mode="二买三买",level=chan["guard"],test="结构候选",guard=chan["guard"],
                why=chan["day"]+" 日线"+chan["level"]+chan["label"]+"候选边界")


def _grade(refs, support, vol, nonnegative):
    for ref in refs:
        # Chan guard is a strict invalidation level, not an artificial 1% band.
        if ref["mode"]=="二买三买":
            ref.update(test="结构候选",guard=ref["level"])
            continue
        ref["guard"]=support[0] if ref["mode"]=="前收支撑" else ref["level"]*.99
        if ref["test"]=="已收回":
            ref["test"]=("缩量收回" if vol is not None and vol<.8 and nonnegative
                         else "收回待确认")


def _technical(code, records, days, now, pct, market_pct, net, net5, net20):
    _require(len(records)>=22)
    pair = pd.DataFrame(records[::-1])
    raw = _validated_daily(pair.drop(columns="adj_factor"))
    _require(raw.trade_date.tolist()==days[-len(raw):] and (raw.vol>0).all())
    adj = pair[["trade_date","adj_factor"]]
    frame = _validated_daily(_qfq_or_error(raw,adj))
    close, last = frame.close, frame.iloc[-1]
    ma = {n:close.rolling(n).mean() for n in (5,10,20,60,250)}
    # Volume changes around corporate actions are not directly comparable.
    vol = float(last.vol/frame.vol.iloc[-6:-1].mean()) if adj.adj_factor.tail(6).nunique()==1 else None
    cross = _cross(frame.iloc[:-1], 20) if len(frame)>=271 else {}
    hits, missing, refs = _patterns(
        raw.trade_date.tolist(), close.to_numpy(), frame.low.to_numpy(), frame.high.to_numpy(),
        {n:x.to_numpy() for n,x in ma.items()}, cross.get("距今交易日") if cross.get("上穿日") else None,
        pct, market_pct, net, net5)
    if len(frame)>=60:
        try:
            chan = _chan(code,raw.tail(90).reset_index(drop=True),adj.tail(90).reset_index(drop=True),now)
            if chan:
                pos = sum(t in hits for t in ("年线金叉","趋势回踩","平台突破"))
                hits.insert(pos,"二买三买")
                refs.append(_chan_ref(chan))
        except sd.BAD:
            missing.append("二买三买")
    else:
        missing.append("二买三买")
    ret5 = 100*(last.close/close.iloc[-6]-1)
    levels = build_key_levels(frame.iloc[:-1].copy()) or {}
    zone = levels.get("entry_zone")
    support = [zone["low"],zone["high"]] if zone else None
    resistance = next(([b["low"],b["high"]] for b in levels.get("resistance",[]) if b["high"]>=last.close),None)
    if support and not refs:
        refs.append(dict(mode="前收支撑",level=support[1],why="前收支撑带上沿",test=_pullback(frame,support[1],band=support)))
    _grade(refs, support, vol, last.close>=last.open)
    return dict(code=code, bars=len(raw), close=float(last.close), pct=pct, net=net, net5=net5,
                net20=net20, ret5=ret5, volume=vol, support=support, resistance=resistance,
                ma20=float(ma[20].iloc[-1]), hits=hits, missing=missing, refs=refs,
                amplitude20=float(((frame.high-frame.low)/close.shift()).tail(20).median()*100),
                up_days=int((close.diff().tail(20)>0).sum()))


def _flow_total(series,code,count):
    values=[row.get(code) for row in series[:count]]
    return math.fsum(values) if len(values)==count and None not in values else None


def _study(root, query, now):
    day, name, kind = (query.get(x,"") for x in ("date","name","study"))
    page = query.get("page","0")
    _require(kind in ("industry","concept") and research.label(name) and len(name)<=80
             and re.fullmatch(r"[0-9]{8}",day) and re.fullmatch(r"[0-9]{1,3}",page))
    try:
        days, versions = sd.calendar(root,now,day)
    except (FileNotFoundError, ValueError):
        days, versions = sd._sessions(root,now,day)
    _require(days[-1]==day and len(days)>=22)
    a = research.Archive(root,now,days[-271:])
    a.versions.update(versions)
    prices = sd._prices(a)
    mapping = sd._industry_map(a) if kind=="industry" else research.members(a,[name])
    members = mapping.get(name,set())
    pool = members.intersection(prices)
    _require(len(pool)>=max(5,.9*len(members)) and sd._pool_id(pool,prices)==query.get("pool"))
    offset = int(page)*PAGE
    codes = sorted(pool,key=lambda c:(-prices[c][2],c))[offset:offset+PAGE]
    _require(bool(codes))
    names = sd._optional(sd._names,a,default={})
    flows = []
    for d in reversed(a.days[-20:]):
        series = sd._optional(research.money,a,d)
        flows.append({c:series.get(c) for c in codes} if series is not None else {})
    # A missing bar or factor is local to a security. If a whole partition is
    # invalid, return only the separately verified close and flow evidence.
    raw = sd._optional(v3_history._paired_suffix, a, codes, default={})
    market_pct = math.fsum(x[1] for x in prices.values())/len(prices)
    items = []
    for code in codes:
        r = dict(code=code,close=prices[code][0],pct=prices[code][1],net=flows[0].get(code),
                 net5=_flow_total(flows,code,5),net20=_flow_total(flows,code,20))
        if time.monotonic()>=a.deadline:
            r["error"]="本次计算预算已用完，仅显示收盘和可核对资金"
        elif not raw.get(code):
            r["error"]="缺少同日配对的日线或复权因子，仅显示收盘和可核对资金"
        elif len(raw[code])<22:
            r["error"]=f"连续配对仅 {len(raw[code])} 日，至少需要 22 日"
        else:
            try:
                _require(abs(raw[code][0]["close"]-prices[code][0])<.005)
                r = _technical(code,raw[code],a.days,now,r["pct"],market_pct,
                               r["net"],r["net5"],r["net20"])
            except sd.BAD:
                r["error"]="连续日线、复权或结构校验未通过"
        items.append(dict(name=names.get(code),**r))
    stamp = a.check()
    return dict(day=day,kind=kind,name=name,page=int(page),size=PAGE,total=len(pool),items=items,
                updated=stamp,checked=now.isoformat())


def response(root, query):
    headers={"Cache-Control":"private, no-store","X-Robots-Tag":"noindex"}
    if not sd.BUSY.acquire(blocking=False):
        return JSONResponse({"error":"另一份研究正在计算，请稍后再查。"},409,headers=headers)
    try:
        result=_study(root,query,datetime.now(research.SHANGHAI))
        return JSONResponse(result,headers=headers)
    except sd.BAD:
        return JSONResponse({"error":"归档、日历或成分版本未通过校验，请刷新榜单。"},422,headers=headers)
    finally:
        sd.BUSY.release()
