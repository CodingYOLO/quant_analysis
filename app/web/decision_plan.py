"""Private next-session watch plans from the already-read desk and adjusted tape.

No quote, no model, no holdings. One bounded, short-lived context under the
existing desk semaphore. A stale context only suppresses the plan.
"""
from dataclasses import dataclass
import hashlib
import math
import time

import pandas as pd

from app.web import decision_scan as scan, sector_desk as desk, sector_study as study
from mcp_server.closed_research import _require, _version


@dataclass(frozen=True)
class Context:
    key: str
    root: object
    day: str
    created: float
    boards: tuple
    versions: dict
    climate: str


_current = None


def environment(market, change):
    if market["up"] * 2 <= market["n"]:
        return "weak", "暂缓新开仓，先查持仓风险", "样本上涨未过半。先等上涨面扩至过半，再看成交额和板块是否跟上。"
    if change is None:
        return "unknown", "量能待核，先保留观察", "上涨已过半，但前五日成交额资料不足，暂不确认买入条件。"
    if change < 0:
        return "thin", "只等回踩，不追高", "上涨过半，成交额仍低于前五日均值。等量能恢复，再确认个股承接。"
    return "open", "优先复核缩量回踩", "上涨过半，成交额达到前五日均值。只考虑板块同步走强且支撑有效的个股。"


def bind(root, day, picks, evidence, market, change):
    global _current
    climate, heading, note = environment(market, change)
    if not picks:
        if climate == "open":
            heading, note = "暂无合适方向，等待扩散", "上涨过半且成交额达到前五日均值，但没有板块同时通过资金、广度与相对表现检查。"
        return dict(heading=heading,note=note,brief=None)
    boards = tuple((p, frozenset(evidence[p["kind"]][p["name"]])) for p in picks)
    versions = evidence["versions"]
    key = hashlib.sha256(repr((root,day,picks,climate,sorted(versions.items()))).encode()).hexdigest()[:24]
    _current = Context(key,root,day,time.monotonic(),boards,versions,climate)
    return dict(heading=heading,note=note,brief=key)


def _rank(r):
    """Rank competing setups before the more expensive prior-session level check."""
    refs = [v for v in r["refs"] if v["mode"] in scan.MODES[1:4]]
    if not refs or any(v["test"]=="结构失守" for v in refs):
        return None
    name = (r["name"] or "").strip().upper()
    if not name or name.startswith(("ST","*ST","SST","S*ST","退市")) or name.endswith("退"):
        return None
    if (r["bars"] < 61 or r["close"] <= r["ma20"] or r["net5"] is None or
            r["net"] is None or r["net5"] <= 0 or r["net"] <= 0 or r["volume"] is None):
        return None
    ref = next((q for q in refs if q["test"]=="缩量收回"),refs[0])
    step = {"缩量收回":0,"收回待确认":1,"回踩待收回":2,"尚未回踩":3}[ref["test"]]
    return (step,abs(r["close"]/ref["level"]-1),-r["amount"],r["code"]),ref


def _levels(tape, code):
    """The shared levels module uses the previous 60 closed bars, never the test bar."""
    i = tape.index[code]
    frame = pd.DataFrame(tape.data[-61:-1,:5,i],columns=["open","high","low","close","vol"])
    frame["trade_date"] = tape.days[-61:-1]
    return study.build_key_levels(frame) or {}


def _evaluate(tape, row, ref, climate, space):
    code, px = row["code"],row["close"]
    levels = _levels(tape,code)
    support = levels.get("entry_zone")
    if support and px < support["low"]:
        return None
    resistance = next(([b["low"],b["high"]] for b in levels.get("resistance",[]) if b["high"]>=px),None)
    zone = [support["low"],support["high"]] if support else None
    room = space(dict(close=px,support=zone,resistance=resistance))
    level = float(ref["level"])
    guard = max(ref["guard"],support["low"] if support else 0)
    upper = level*1.01
    if not 0 < guard < level or px<=guard:
        return None
    daily = [d.get(code) for d in tape.flows]
    _require(len(daily)==5 and all(n is not None and math.isfinite(n) for n in daily))
    positive = sum(x>0 for x in daily)
    previous = math.fsum(daily[1:])
    beyond = px>upper
    # For a FUTURE retest the last high is already known. Do not label that
    # high as overhead resistance today, or use it to confirm today's retest.
    high = float(tape.data[-1,1,tape.index[code]])
    obstacles = [b["low"] for b in levels.get("resistance",[]) if b["low"]>level]
    if high>level:
        obstacles.append(high)
    obstacle = min(obstacles,default=None)
    # Equal absolute distance to the first obstacle and the reference low.
    # A ceiling for review after reclaiming the level, not a forecast.
    ceiling = min(upper,(obstacle+guard)/2) if obstacle else None
    allowed = ceiling is not None and ceiling>level and support is not None
    status, objection, priority = "等回踩","尚未完成缩量收回，接近参考位也须等收盘确认。",2
    if not allowed:
        status, objection, priority = "暂不考虑","缺少可核对的支撑或上方空间不足，先等结构重建。",5
    elif positive<3 or previous<=0:
        status,priority = "等资金持续",3
        objection = ("剔除本日后，前四日合计没有净流入，警惕单日拉动。" if previous<=0
                     else "近五日只有两天净流入，持续性不足。")
    elif beyond:
        status = "等回踩"
        objection = f"收盘高出观察区上沿 {(px/upper-1)*100:.1f}%，直接走高就放弃追价。"
    elif room["ratio"] is None:
        status,objection,priority = "空间待核","缺少完整前收支撑或压力，不推算上行空间。",4
    elif room["ratio"]<1 or resistance[0]<=upper or px>ceiling:
        status,objection,priority = "空间不足","当前上方空间不足，或回踩区与压力重叠。",5
    elif ref["test"]=="缩量收回":
        if climate=="open":
            status,objection,priority = "条件买入候选","已缩量收回，下一交易日仍需确认板块和价格。",0
        else:
            status,objection,priority = "等大盘确认","个股已缩量收回，大盘广度或量能仍未确认。",1
    elif ref["test"]=="收回待确认":
        status,objection = "等缩量企稳","触位后收回，但量能或日内收盘强度未达条件。"
    elif ref["test"]=="回踩待收回":
        status,objection = "等收回","虽已触及观察区，收盘还没有收回参考位。"
    fields = {k:row[k] for k in ("code","name","close","pct","net","net5","volume","ret5")}
    return dict(fields,mode=ref["mode"],reason=ref["why"],test=ref["test"],level=level,
                obstacle=obstacle,ceiling=ceiling if allowed else None,climate=climate,
                zone=[guard,upper],pressure=resistance[0] if resistance else None,
                positive=positive,previous=previous,status=status,caution=objection,priority=priority)


def _board(tape, p, members, used, climate, space):
    pool = members.intersection(tape.prices)
    _require(len(pool)==p["matched"] and desk._pool_id(pool,tape.prices)==p["pool"])
    shortlist = []
    for code in pool:
        r = tape.rows.get(code)
        if r and code not in used:
            ranked = _rank(r)
            if ranked:
                shortlist.append(ranked)
    finalists = []
    for rank, ref in sorted(shortlist)[:5]:
        row = tape.rows[rank[-1]]
        try:
            pick = _evaluate(tape,row,ref,climate,space)
        except desk.BAD:
            continue
        if pick:
            finalists.append((pick["priority"], rank, pick))
    result = dict(pool=p["pool"],kind=p["kind"],name=p["name"],count=len(shortlist),checked=min(5,len(shortlist)))
    if finalists:
        chosen = min(finalists)[-1]
        used.add(chosen["code"])
        result["stock"] = chosen
    return result


def combine(root, day, key, version, space):
    c, t = _current,scan._snapshot
    _require(c and c.key==key and c.day==day and c.root==root and time.monotonic()-c.created<600)
    _require(t and t.complete and t.day==day and t.root==root and t.revision==version)
    def verify():
        _require(t.current() and all(_version(p,32<<20)==v and t.versions.get(p,v)==v
                                    for p,v in c.versions.items()))
    verify()
    used, boards = set(), []
    for p, members in c.boards:
        try:
            boards.append(_board(t,p,members,used,c.climate,space))
        except desk.BAD:
            boards.append(dict(pool=p["pool"],kind=p["kind"],name=p["name"],unavailable=True))
    verify()
    return boards
