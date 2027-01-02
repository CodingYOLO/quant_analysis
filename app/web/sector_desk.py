"""Personal sector desk. Read existing closed partitions, never call providers or warmups."""
from __future__ import annotations

import logging
import hashlib
import math
import re
import sqlite3
from datetime import datetime, timedelta
from threading import BoundedSemaphore

import pyarrow.parquet as pq

from app.factors.theme_wide import _is_junk_concept
from app.nodes import sector_brief as brief
from app.strategy.sector_attribution import _compound_pct
from app.strategy.sector_diagnosis import STATES
from app.strategy.sector_scope import _is_broad_theme
from mcp_server import v3_research as research
from mcp_server.closed_research import _require, _version
from mcp_server.context_cache import _Files
from mcp_server.factor_screen_preview import cached_session
from mcp_server.v3_series import calendar

log = logging.getLogger(__name__)
BUSY = BoundedSemaphore(1)
BAD = research.BAD + (sqlite3.Error, RecursionError)
CODE = re.compile(r"[0-9]{6}\.(?:SH|SZ|BJ)")
MA = ("ma5", "ma20", "ma60")


def _optional(reader, *args, default=None):
    try:
        return reader(*args)
    except BAD as exc:
        log.debug("板块全景缺项 %s (%s)", reader.__name__, type(exc).__name__)
        return default


def _sessions(root, now, requested):
    """Use the exchange calendar, never the latest filename or weekday guesses."""
    if not requested:
        _, requested = cached_session(root, now)
    elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", requested):
        requested = requested.replace("-", "")
    _require(not root.is_symlink() and type(requested) is str and
             re.fullmatch(r"[0-9]{8}", requested) and requested+"150000" <= now.strftime("%Y%m%d%H%M%S"))
    end = datetime.strptime(requested, "%Y%m%d")
    try:
        days, versions = calendar(root, now, requested)
    except (FileNotFoundError, ValueError):
        # Older archives can predate v45. Only a complete exchange window ending on D qualifies.
        start = end - timedelta(days=57)
        path = root/"tushare_trade_cal"/f"{start:%Y%m%d}_{requested}.parquet"
        versions = {path: _version(path, 2 << 20)}
        with pq.ParquetFile(path) as pf:
            _require(pf.metadata.num_rows == 58 and pf.num_row_groups <= 8)
            rows = pf.read(columns=["cal_date", "is_open"], use_threads=False).to_pylist()
        table = {r["cal_date"]: r["is_open"] for r in rows}
        _require(all(table.get(f"{start+timedelta(days=i):%Y%m%d}") in (0, 1) for i in range(58)))
        days = sorted(k for k, v in table.items() if v)
    _require(len(days) >= 24 and days[-1] == requested)
    return days[-24:], versions


def _diagnosis(a, d):
    doc = research.diagnosis(a, d)
    end = a.days.index(d)+1
    _require(doc["date"] == d and doc["flow_map"]["dates"][-5:] == a.days[end-5:end]
             and 0 < len(doc["sectors"]) == doc["n_total"] <= 500)
    return research.unique(doc["sectors"]), doc


def _industry(a):
    current, doc = _diagnosis(a, a.day)
    rounded = research.unique(r for r in doc["flow_rows"] if r["kind"] == "行业")
    data = {a.day: current}
    for d in reversed(a.days[-20:-1]):
        if not (a.root/"sector_diagnosis"/(d+"_L2_v10.json")).exists():
            continue
        data[d] = _optional(_diagnosis, a, d, default=({}, {}))[0]
    out = {}
    for name, item in current.items():
        if not brief._number(item.get("n"), 5, 10000):
            continue
        path = [research.number(data.get(d, {}).get(name, {}).get("net_today")) for d in a.days[-20:]]
        if path[-1] is None:
            continue
        # Only fill absent partitions from the same dated five-point archive.
        # A present but invalid partition is never replaced. Mark reduced precision.
        f = rounded.get(name, {})
        seq = f.get("net_seq")
        approx = False
        if (isinstance(seq, list) and len(seq) == 5 and all(brief._number(x) for x in seq)
                and f.get("n") == item["n"] and f.get("f1d") == path[-1]
                and brief._number(item.get("net5")) and f.get("net5") == item["net5"]
                and abs(math.fsum(seq)-item["net5"]) < .301
                and all(x is None or abs(x-y) <= .05001 for x, y in zip(path[-5:], seq))):
            for i, d in enumerate(a.days[-5:-1]):
                if d not in data:
                    path[i-5] = seq[i]
                    approx = True
        state = item.get("state")
        out[name] = dict(path=path, approx=approx, reported=item["n"],
                         state=state if state in STATES else None,
                         diagnostic_return=research.number(item.get("ret5")),
                         ma=[item.get(k) if brief._number(item.get(k), 0, 100) else None for k in MA])
    return out


def _concept(a):
    # Allow the concept board to work when the SW diagnosis is absent.
    path = a.root/"ths_concept_flow"/(a.day+".parquet")
    a.watch(path, a.day)
    with pq.ParquetFile(path) as pf:
        _require(50 <= pf.metadata.num_rows <= 5000 and pf.num_row_groups <= 32 and
                 sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) <= 8 << 20)
        names = {s for s in pf.read(columns=["name"], use_threads=False).column(0).to_pylist()
                 if research.label(s) and not _is_junk_concept(s)}
    tracks = research.concept_days(a, a.days[-20:], names)
    out = {}
    for name, series in tracks.items():
        count = a.company_counts.get(name)
        path = [x for x, _ in series]
        change = [y for _, y in series[-5:]]
        if count is None or count < 5 or path[-1] is None:
            continue
        out[name] = dict(path=path, approx=False, reported=count, ma=[None]*3,
                         broad=_is_broad_theme(dict(theme_type="concept", theme_name=name)),
                         pct=change[-1], ret5=_compound_pct(change) if None not in change else None)
    return out


def _industry_map(a):
    # Same-week SW classification, captured by the close. No use of today's mapping for old dates.
    p, _ = research.weekly(a, "tushare_sw_industry_l3")
    with pq.ParquetFile(p) as pf:
        _require(4000 <= pf.metadata.num_rows <= 15000 and pf.num_row_groups <= 64)
        frame = pf.read(columns=["ts_code", "l2_name"], use_threads=False).to_pandas()
    _require(frame.ts_code.is_unique and frame.ts_code.notna().all())
    return {k: set(v.ts_code) for k, v in frame.groupby("l2_name", observed=True)}


def _prices(a):
    table = research.fixed_table(a, "tushare_daily", a.day, ["close", "pre_close", "pct_chg", "amount"], 4000)
    prices = {}
    for code, _, c, pre, pct, amt in table.itertuples(index=False, name=None):
        if (isinstance(code, str) and CODE.fullmatch(code) and brief._number(c, .001)
                and brief._number(pre, .001) and brief._number(amt, .001, 1e12)
                and brief._number(pct, -100, 1e5) and abs(100*(c/pre-1)-pct) < .05):
            prices[code] = (c, pct, amt)
    _require(len(prices) >= 4000)
    return prices


def _names(a):
    d = datetime.strptime(a.day, "%Y%m%d")
    path = a.root/"tushare_stock_basic"/(a.day+".parquet")
    stamp = a.watch(path, (d-timedelta(days=1)).strftime("%Y%m%d"), 4 << 20)
    _require(datetime.fromtimestamp(stamp[3]/1e9, research.SHANGHAI).strftime("%Y%m%d") == a.day)
    with pq.ParquetFile(path) as pf:
        _require(4000 <= pf.metadata.num_rows <= 15000 and pf.num_row_groups <= 64)
        frame = pf.read(columns=["ts_code", "name"], use_threads=False).to_pandas()
    _require(frame.ts_code.is_unique)
    return {c: n for c, n in zip(frame.ts_code, frame.name) if brief.label(n)}


def _factors(a, prices):
    files = _Files(a.root, a.now)
    frame = files.read("factor_table", a.day, "close above_ma5 above_ma20 above_ma60", lower=4000)
    _require(frame.ts_code.is_unique)
    a.versions.update(files.seen)
    return {code: flags for code, close, *flags in frame.itertuples(index=False, name=None)
            if code in prices and brief._number(close, .001) and abs(close-prices[code][0]) < .005}


def _pool_id(matched, prices):
    return hashlib.sha256(repr([(c, prices[c]) for c in sorted(matched)]).encode()).hexdigest()[:24]


def _participation(row, codes, prices, factors, names, flows, kind):
    matched = codes.intersection(prices)
    n = len(matched)
    row.update(mapped=len(codes), matched=n)
    if n < 5 or n < .9*len(codes):
        return
    row["up"] = sum(prices[c][1] > 0 for c in matched)
    row["pool"] = _pool_id(matched, prices)
    row["equal_pct"] = math.fsum(prices[c][1] for c in matched)/n
    # Same paired denominator for both boards. The concept vendor's net is a different series.
    paired = matched.intersection(flows)
    row["paired"] = len(paired)
    if len(paired) >= max(5, .9*len(codes)):
        from app.strategy.sector_metrics import _safe_div
        row["pressure"] = _safe_div(math.fsum(flows[c] for c in paired),
                                    math.fsum(prices[c][2] for c in paired)/100000)
    # High turnover representatives, never a stock recommendation or top performer claim.
    row["stocks"] = [dict(code=c, name=names.get(c), pct=prices[c][1], net=flows.get(c))
                     for c in sorted(matched, key=lambda x: (-prices[x][2], x))[:2]]
    if kind == "concept":
        flags = [factors[c] for c in matched if c in factors]
        row["valid"] = []
        for i in range(3):
            vals = [f[i] for f in flags if type(f[i]) in (bool, float, int) and f[i] in (0, 1)]
            row["valid"].append(len(vals))
            if len(vals) >= max(5, .9*len(codes)):
                row["ma"][i] = round(100*sum(vals)/len(vals), 2)


def _context(a, boards, *, evidence=None):
    prices = _optional(_prices, a, default={})
    if not prices:
        for board in boards.values():
            for row in board.values():
                row.update(mapped=None, matched=None)
        return None
    factors = _optional(_factors, a, prices, default={})
    names = _optional(_names, a, default={})
    money = _optional(research.money, a, a.day)
    flows = money.to_dict() if money is not None else {}
    for kind, board in boards.items():
        if not board:
            continue
        if kind == "industry":
            mapping = _optional(_industry_map, a, default={})
        else:
            mapping = _optional(research.members, a, list(board), default={})
        if evidence is not None:
            # Internal only. Reuse the exact memberships without a second concept read.
            evidence[kind] = mapping
        for name, row in board.items():
            _participation(row, mapping.get(name, set()), prices, factors, names, flows, kind)
        if kind == "concept":
            # Compare the most active themes only, keeping all membership sets on the server.
            top = sorted((n for n, r in board.items() if r.get("pool") and not r.get("broad") and r.get("path") and r["path"][-1]>=.005),
                         key=lambda n: (-board[n]["path"][-1], n))[:10]
            groups = {n: mapping[n].intersection(prices) for n in top}
            for name, members in groups.items():
                for other, peers in groups.items():
                    if name == other:
                        continue
                    shared = len(members & peers)
                    if shared*2 >= min(len(members),len(peers)):
                        board[name].setdefault("overlap", []).append([other, shared, len(peers)])
    return dict(up=sum(x[1] > 0 for x in prices.values()), n=len(prices),
                equal_pct=math.fsum(x[1] for x in prices.values())/len(prices))


def _heat(a, boards):
    heat, old, llm, version = brief._themes(a.root, a.day, a.days[-2], a.now)
    _require(datetime.fromtimestamp(version[3]/1e9, research.SHANGHAI) <= a.now)
    date = datetime.strptime(a.day, "%Y%m%d").date().isoformat()
    for kind, board in boards.items():
        for name, row in board.items():
            key = (kind, name)
            score = heat.get(key, {}).get("heat_score")
            if brief._number(score, 0, 100):
                row["heat"] = score
                prior = old.get(key, {}).get("heat_score")
                if brief._number(prior, 0, 100):
                    row["delta"] = round(score-prior, 1)
            opinion = llm.get(key)
            if opinion and brief._number(opinion.get("score_llm"), 0, 100):
                row["ai"] = opinion["score_llm"]
                row["news"] = brief._headline(opinion, date)
    return version


def _classify(row, market):
    """Decision aid, not an alpha score. No promotion on missing samples."""
    path = row.pop("path")
    row["history"] = path
    last = path[-1]
    trail = path[-5:]
    prior = research.net(trail[:-1], 4)
    five = research.net(path, 5)
    count = sum(n > 0 for n in trail) if five is not None and not row["approx"] else None
    row.update(flow=trail, today=last, five=five, prior=prior, positive=count,
               ten=research.net(path, 10), twenty=research.net(path, 20))
    row["change"] = (brief._change(trail) if trail[-2] is not None else "前日缺档")
    # Never infer a sign change from a displayed zero or a rounded archive.
    if row["approx"] or any(x is not None and 0 < abs(x) < .005 for x in trail[-2:]):
        row["change"] = "仅看方向"
    if row.get("broad"):
        return "宽泛分类"
    if abs(last) < .005:
        return "接近持平"
    up, matched = row.get("up"), row.get("matched", 0)
    if last < 0:
        if (up is not None and up*2 > matched) or (row.get("pct") or 0) > 0:
            return "价资分歧"
        if row["change"] == "流出收窄，仍为负":
            return "流出收窄"
        return "仍在流出"
    if five is None:
        return "缺历史"
    if row["approx"]:
        return "近似序列"
    if abs(five) < .005:
        return "接近持平"
    if five < 0:
        return "单日修复"
    if prior < .005:
        return "单日拉动"
    if (count < 3 or sum(n >= .005 for n in trail) < 3 or row.get("state") == "顶背离"
            or (row.get("pct") is not None and row["pct"] <= 0)):
        return "等确认"
    if (up is None or market is None or row["ma"][1] is None
            or matched < .9*row["reported"] or row["reported"] < .9*matched
            or (row.get("pct") is None and "pct" in row)):
        return "广度待核"
    if (2*up > matched and up*market["n"] >= matched*market["up"] and row["ma"][1] > 50):
        return "优先复核"
    return "等扩散"


def _phase(r, market):
    """Close-only hypotheses. Net flows and participation are separate observations."""
    if r.get("broad") or not market or r.get("up") is None or r.get("approx"):
        return "待核"
    r["relative"] = r["equal_pct"]-market["equal_pct"]
    if min(r["matched"],r["reported"]) < .9*max(r["matched"],r["reported"]):
        return "待核"
    trail = r["flow"]
    if None in trail or r["ma"][1] is None:
        return "待核"
    a, b = math.fsum(trail[:2])/2, math.fsum(trail[2:4])/2
    last = trail[-1]
    r["pace"] = [a,b,last]
    r["accel"] = b-a
    gross = math.fsum(x for x in trail if x>0)
    r["balance"] = round(100*math.fsum(trail)/gross, 2) if gross >= .005 else None
    spreading = r["up"]*2 > r["matched"] and r["relative"] > 0
    healthy = r["ma"][1] > 50
    if r.get("state") == "顶背离" or (last>=.005 and (r.get("pressure") or 0)<0):
        return "分歧"
    if last <= -.005:
        if r["equal_pct"]>0 or r["prior"]>0:
            return "分歧"
        if r["five"]<0 and not healthy and r["relative"]<0:
            return "退潮"
    if last >= .005 and r["five"] >= .005:
        if r.get("pressure") is None:
            return "待核"
        if spreading and a<0 and b>0 and healthy and r["equal_pct"]>0:
            return "再启动观察"
        if r["tag"] == "优先复核" and spreading and r["equal_pct"]>0:
            if a>0 and b>a and last>b:
                return "加速"
            return "主升观察"
        if abs(r["equal_pct"])<1 and r["positive"]>=3 and r["prior"]>0:
            return "潜伏观察"
        if spreading and r["equal_pct"]>0 and a<=0:
            return "启动观察"
    return "分歧" if r["tag"]=="价资分歧" else "等待确认"


def _build(root, now, requested, *, evidence=None):
    days, versions = _sessions(root, now, requested)
    a = research.Archive(root, now, days)
    a.versions.update(versions)
    boards = dict(industry=_optional(_industry, a, default={}), concept=_optional(_concept, a, default={}))
    market = _context(a, boards, evidence=evidence)
    heat = _optional(_heat, a, boards)
    rows = []
    for kind, board in boards.items():
        for name, row in sorted(board.items()):
            row.update(name=name, kind=kind)
            row["tag"] = _classify(row, market)
            row["phase"] = _phase(row, market)
            rows.append(row)
    if heat is not None and _optional(brief._stamp, root/"theme_heat.db") != heat:
        heat = None
        for row in rows:
            for key in ("heat","ai","delta","news"):
                row.pop(key, None)
    a.check()
    if evidence is not None:
        evidence["versions"] = dict(a.versions)
    if not requested:
        _require(cached_session(root, now)[1] == a.day)
    updated = {path.parent.name: datetime.fromtimestamp(stamp[3]/1e9, research.SHANGHAI).strftime("%m-%d %H:%M")
               for path, stamp in a.versions.items() if path.stem.startswith(a.day)}
    if heat:
        updated["heat"] = datetime.fromtimestamp(heat[3]/1e9, research.SHANGHAI).strftime("%m-%d %H:%M")
    return dict(day=a.day, dates=days[-5:], history_days=days[-20:], market=market, rows=rows, updated=updated,
                checked=now.strftime("%Y-%m-%d %H:%M:%S"))


def desk(root, requested="", *, now=None):
    """Render once per explicit navigation; filtering never issues another query."""
    if not BUSY.acquire(blocking=False):
        return dict(error="另一份板块全景正在生成，请稍后刷新。")
    try:
        now = (now or datetime.now(research.SHANGHAI)).astimezone(research.SHANGHAI)
        return _build(root, now, requested)
    except Exception as exc:
        log.warning("板块全景暂不可用 (%s)", type(exc).__name__)
        return dict(error="该日尚未收盘、日历缺失或归档校验未通过。请选择已收盘的交易日。")
    finally:
        BUSY.release()
