"""Signed-in, read-only decision views. The only personal read is the owner's risk check."""
from contextlib import closing
from datetime import datetime
import math
import re
import sqlite3

from fastapi.responses import JSONResponse

from app.web import decision_plan, decision_scan as scan, sector_desk as sd, sector_study as ss
from mcp_server import v3_history, v3_research as research, v33_diagnosis as diag
from mcp_server.closed_research import _require

HEADERS = {"Cache-Control":"private, no-store","X-Robots-Tag":"noindex","Vary":"Cookie, Authorization"}


def _archive(root, now, day, long=False):
    if long:
        try:
            days, versions = sd.calendar(root,now,day)
        except (FileNotFoundError,ValueError):
            days, versions = sd._sessions(root,now,day)
    else:
        days, versions = sd._sessions(root,now,day)
    _require(days[-1]==day)
    a = research.Archive(root,now,days[-271:])
    a.versions.update(versions)
    return a


def focus(rows):
    """Site classifications, one slot per distinct direction. No cross-source amount ranks."""
    leads = [r for r in rows if r.get("pool") and not r.get("broad") and not r.get("approx")
             and r["tag"]=="优先复核" and r["phase"] not in ("分歧","待核","退潮")
             and r.get("pressure") is not None and r["pressure"]>0 and r.get("relative",0)>0]
    leads.sort(key=lambda r:(-r["positive"],-r["up"]/r["matched"],-r["relative"],r["name"]))
    chosen = []
    for r in leads:
        if any(r["name"]==p["name"] or (r["kind"]==p["kind"] and
               any(x[0]==p["name"] for x in r.get("overlap",[]))) for p in chosen):
            continue
        chosen.append({k:r.get(k) for k in ("name","kind","phase","positive","up","matched",
                                            "relative","today","five","pool","pressure")})
        if len(chosen)==3:
            break
    return chosen


def overview(root,now,day):
    evidence = {}
    data = sd._build(root,now,day,evidence=evidence)
    a = _archive(root,now,day)
    market = data["market"]
    _require(market and market["n"]>0)
    series = []
    for d in a.days[-6:]:
        part = research.Archive(root,now,[d])
        prices = sd._optional(sd._prices,part)
        a.versions.update(part.versions)
        if not prices:
            series.append(None)
            continue
        series.append(dict(up=sum(x[1]>0 for x in prices.values()),n=len(prices),
                           turnover=math.fsum(x[2] for x in prices.values())/100000))
    latest = series[-1]
    _require(latest and latest["n"]==market["n"] and latest["up"]==market["up"])
    verified = a.check()
    change = None
    if len(series)==6 and all(series):
        change = (latest["turnover"]*5/math.fsum(x["turnover"] for x in series[:-1])-1)*100
    picks = focus(data["rows"])
    for path, version in a.versions.items():
        _require(evidence["versions"].get(path,version)==version)
        evidence["versions"][path] = version
    plan = decision_plan.bind(root,day,picks,evidence,market,change)
    return dict(plan,day=day,market=market,turnover=latest["turnover"],
                change=change,series=series,dates=a.days[-6:],picks=picks,updated=verified,
                boards={k:sum(r["kind"]==k for r in data["rows"]) for k in ("industry","concept")})


def _mine(root):
    from app.strategy.db import _DB_FILENAME
    path = root/_DB_FILENAME
    _require(path.is_file() and not path.is_symlink())
    # No init_db, portfolio refresh, notes, cost basis, shares or second profile.
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.15)) as db:
        db.execute("PRAGMA query_only=ON")
        return db.execute("SELECT ts_code, stop_loss FROM watchlist "
                          "WHERE owner='me' AND is_holding=1 ORDER BY ts_code").fetchall()


def _risk(price, stop, above, flow):
    from app.strategy.portfolio import _health
    if price is None:
        return "资料不足","缺同日有效收盘，不能判断是否触及风险线"
    if stop is not None and (research.number(stop) is None or stop<=0):
        stop = None
    level, _ = _health(dict(price=price,stop_loss=stop,above_ma20=above,main_flow_3d=flow))
    if stop and price<=stop:
        return "触及风险线","收盘已到或低于你设置的止损价，复核原计划"
    if level=="red":
        return "优先复核","收盘未站上 MA20，近三日大单亦明显净流出"
    if level=="yellow":
        desc = "收盘未站上 MA20" if above is False else "近三日大单明显净流出"
        return "留意",desc+"，核对原有持仓依据"
    if above is None or flow is None or not stop:
        return "资料不足","缺少完整判断条件，暂不能排除风险"
    return "未触发","当前收盘、MA20 和大单三项未触发预警"


def risks(root,now,day):
    mine = _mine(root)
    if not mine:
        return dict(day=day,items=[],alerts=0,unknown=0)
    a = _archive(root,now,day)
    prices = sd._prices(a)
    flags = sd._optional(sd._factors,a,prices,default={})
    names = sd._optional(sd._names,a,default={})
    orders = [sd._optional(research.money,a,d,default={}) for d in reversed(a.days[-3:])]
    items = []
    for code,limit in mine:
        if not isinstance(code,str) or not sd.CODE.fullmatch(code):
            items.append(dict(state="资料不足",why="证券标识无法匹配"))
            continue
        px = prices.get(code,(None,))[0]
        field = flags.get(code,(None,None))[1]
        above = bool(field) if type(field) in (int,float,bool) and field in (0,1) else None
        flow = ss._flow_total(orders,code,3)
        stop = limit if research.number(limit) is not None and limit>0 else None
        state,why = _risk(px,stop,above,flow)
        missing = [n for n,v in (("收盘",px),("止损价",stop),("MA20",above),("三日资金",flow)) if v is None]
        items.append(dict(code=code,name=names.get(code),state=state,why=why,missing=missing))
    order = ["触及风险线","优先复核","留意","资料不足","未触发"]
    items.sort(key=lambda x:order.index(x["state"]))
    return dict(day=day,items=items,alerts=sum(r["state"] in order[:3] for r in items),
                unknown=sum(r["state"]=="资料不足" for r in items),updated=a.check())


def _space(row):
    px = row["close"]
    support,resist = row.get("support"),row.get("resistance")
    down = 100*(1-support[0]/px) if support and px>support[0]>0 else None
    up = max(0.,100*(resist[0]/px-1)) if resist and resist[1]>=px else None
    return dict(up=up,down=down,ratio=up/down if up is not None and down else None)


def _guidance(r):
    if r.get("technical_gap"):
        return "资料不足",r["technical_gap"],"待连续日线与复权因子配对后复核",None
    refs = r["refs"]
    good = next((q for q in refs if q["test"]=="缩量收回"),None)
    lost = next((q for q in refs if q["test"]=="结构失守"),None)
    ref = lost or good or next((q for q in refs if q["test"]!="结构候选"), None)
    guard = r["support"][0] if r.get("support") else None
    if ref:
        guard = ref["guard"]
    if not lost and r.get("support") and r["close"]<r["support"][0]:
        guard = r["support"][0]
    if lost or (r.get("support") and r["close"]<r["support"][0]):
        return "支撑失守","收盘低于前期结构下沿","先观察能否收回原支撑区，再评估回踩",guard
    if r["ret5"]>0 and r["net5"] is not None and r["net5"]<0:
        return "价格与资金背离","近五日价格上涨，大单合计净流出","等大单净额改善并复核板块上涨面",guard
    if r["space"]["ratio"] is not None and r["space"]["ratio"]<1:
        return "上方空间受限","至前方压力的距离小于至支撑下沿的距离","等压力被有效突破，或回落后重新复核",guard
    if good:
        return "缩量收回",good["why"],"下一交易日观察支撑能否守住、板块是否同步走强",guard
    return "等待确认",ref["why"] if ref else "缺少可确认的回踩证据","观察是否实际触及支撑、缩量并收回",guard


def card(root,now,day,symbol,version=None):
    _require(0<len(symbol)<=32)
    tape = scan._snapshot
    if version:
        _require(tape and tape.root==root and tape.day==day and tape.complete
                 and tape.revision==version and tape.current())
    a = _archive(root,now,day,long=True)
    prices = sd._prices(a)
    names = sd._optional(sd._names,a,default={})
    codes = [c for c in prices if symbol.upper() in (c,c[:6]) or names.get(c)==symbol]
    _require(len(codes)==1)
    code = codes[0]
    close,pct,_ = prices[code]
    market = math.fsum(x[1] for x in prices.values())/len(prices)
    orders = [sd._optional(research.money,a,d,default={}) for d in reversed(a.days[-20:])]
    flow = [ss._flow_total(orders,code,n) for n in (1,5,20)]
    row = dict(code=code,close=close,pct=pct,net=flow[0],net5=flow[1],net20=flow[2],
               technical_gap="连续日线或复权配对不足，保留独立收盘和资金")
    raw = sd._optional(v3_history._paired_suffix,a,[code],default={}).get(code)
    if raw and len(raw)>=22 and abs(raw[0]["close"]-close)<.005:
        study = sd._optional(ss._technical,code,raw,a.days,now,pct,market,*flow)
        if study:
            row = study
    chips = diag.partition(a,"tushare_cyq_perf_all",day,["weight_avg","winner_rate","cost_85pct"],[code]).get(code)
    if chips and chips["weight_avg"]>0 and chips["cost_85pct"]>0 and 0<=chips["winner_rate"]<=100:
        row.update(cost=chips["weight_avg"],winner=chips["winner_rate"],p85=chips["cost_85pct"])
    row["space"] = _space(row)
    state,why,confirm,guard = _guidance(row)
    if version:
        _require(scan._snapshot is tape and tape.current())
    return dict(row,day=day,name=names.get(code),updated=a.check(),state=state,why=why,
                confirm=confirm,guard=guard)


def response(root,query):
    if not sd.BUSY.acquire(blocking=False):
        return JSONResponse({"error":"另一项研究正在读取，请稍后再试"},409,headers=HEADERS)
    try:
        now = datetime.now(research.SHANGHAI)
        view = query.get("view")
        trade,latest = sd.cached_session(root,now)
        day = query.get("date") or latest
        _require(day and re.fullmatch(r"[0-9]{8}",day) and day+"150000"<=now.strftime("%Y%m%d%H%M%S"))
        if view=="overview":
            result = overview(root,now,day)
        elif view=="risks":
            _require(day==latest and trade is not None and not query.get("date"))
            result = risks(root,now,day)
        elif view=="scan":
            result = scan.scan(root,now,day,query)
            if query.get("brief") and not result.get("pending"):
                result["plans"] = sd._optional(decision_plan.combine, root,day,
                                                query["brief"],result["version"],_space)
        elif view=="card":
            result = card(root,now,day,query.get("symbol","").strip(),query.get("version"))
        else:
            raise ValueError
        if not query.get("date"):
            _require(sd.cached_session(root,datetime.now(research.SHANGHAI))==(trade,latest))
        return JSONResponse(dict(result,day=day,latest=day==latest,trading=trade,
                                 checked=now.strftime("%Y-%m-%d %H:%M:%S")),headers=HEADERS)
    except sd.BAD:
        return JSONResponse({"error":"范围或数据版本无法核对，请刷新。缺档、停牌或标识不唯一时不作推断。"},422,headers=HEADERS)
    finally:
        sd.BUSY.release()
