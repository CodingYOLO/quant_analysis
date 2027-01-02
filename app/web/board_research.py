"""Authenticated research views. One closed archive per request, no writing/backfill."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta
import json
import math
import sqlite3

import numpy as np
import pyarrow.parquet as pq

from app.web import sector_desk as sd
from mcp_server import v3_research as research
from mcp_server.closed_research import _require
from mcp_server.v33_diagnosis import bounded


def _members(a, kind, name, prices):
    _require(kind in ("industry", "concept") and research.label(name))
    index = sd._industry_map(a) if kind == "industry" else research.members(a, [name])
    members = index.get(name, set())
    pool = members.intersection(prices)
    _require(len(pool) >= max(5, .9*len(members)))
    return pool, sd._pool_id(pool, prices)


def _factor_rows(a, pool, prices):
    from app.strategy.screener import _FACTOR_TABLE_VERSION
    from mcp_server.factor_screen_preview import load_existing_factor_cache
    _require(_FACTOR_TABLE_VERSION == "v45")
    path = a.root / "factor_table" / (a.day+"_v45.parquet")
    a.watch(path, a.day, 32 << 20)
    with pq.ParquetFile(path) as pf:
        columns = pf.schema.names
    table = bounded(path, columns, 96 << 20).to_pandas(use_threads=False)
    checked, meta = load_existing_factor_cache(a.root, as_of_date=a.now.strftime("%Y%m%d"), required_day=a.day)
    _require(checked is not None and meta.get("daily_cross_checked"))
    _require(4000 <= len(table) <= 12000 and table.ts_code.is_unique and table.ts_code.notna().all())
    subset = table[table.ts_code.isin(pool)].copy()
    subset = subset[(subset.close-subset.ts_code.map(lambda c: prices[c][0])).abs() < .005]
    _require(not subset.empty and "close" in subset)
    return subset


def _filters(a, frame, body):
    from app.strategy import screener as sc
    keys = body.get("factors", [])
    extra = list(body.get("customs") or [])
    sort = body.get("sort_by", "rps120")
    _require(isinstance(keys, list) and all(k in sc._FACTOR_INDEX for k in keys))
    _require(sort in frame.columns and not body.get("industry") and not body.get("realtime"))
    _require(len(extra) <= len(sc._CUSTOM_COLS)*2 and len(keys) <= len(sc._FACTOR_INDEX))
    checks = [sc._FACTOR_INDEX[k] for k in keys]
    for f in extra:
        _require(f["col"] in sc._CUSTOM_COLS and f["op"] in sc._CUSTOM_OPS
                 and research.number(f["val"]) is not None)
        checks.append(f)
    if body.get("custom"):
        c = body["custom"]
        n = c["n"]
        _require(type(n) is int and 1 <= n < len(a.days) and c["op"] in sc._CUSTOM_OPS
                 and research.number(c["val"]) is not None)
        old = research.fixed_table(a, "tushare_daily", a.days[-1-n], ["close"], 4000)
        start = frame.ts_code.map(old.set_index("ts_code").close)
        frame["period_change"] = 100*(frame.close/start.where(start.gt(0))-1)
        checks.append(dict(c, col="period_change"))
    _require(checks and all(f["col"] in frame for f in checks))
    # Missing evidence must not pass negative boolean conditions.
    selected = frame[list(dict.fromkeys(f["col"] for f in checks))]
    usable = selected.notna().all(axis=1) & np.isfinite(selected.select_dtypes("number")).all(axis=1)
    for f in checks:
        if f["op"] in ("true","false"):
            usable &= frame[f["col"]].isin([True,False])
    sample = frame.loc[usable].copy()
    limit = int(body.get("limit", 100))
    _require(1 <= limit <= 100)
    if body.get("custom"):
        passed = sc._apply_condition(sample, checks[-1]).fillna(False)
        sample = sample.loc[passed]
    result = sc._screen_frame(sample.replace([np.inf, -np.inf], np.nan), keys, extra, sort, limit)
    return result, int(usable.sum())


def scoped_screen(root, body, now=None):
    if not sd.BUSY.acquire(blocking=False):
        return dict(ok=False, error="另一份板块研究正在计算，请稍后再查。")
    try:
        now = now or datetime.now(research.SHANGHAI)
        board = body["board"]
        day = body["date"]
        _require(day and day == board["day"] and len(day)==8)
        days, versions = sd._sessions(root, now, day)
        a = research.Archive(root, now, days)
        a.versions.update(versions)
        prices = sd._prices(a)
        pool, key = _members(a, board["kind"], board["name"], prices)
        _require(key == board["pool"])
        try:
            frame = _factor_rows(a, pool, prices)
        except FileNotFoundError:
            return dict(ok=False, error="该交易日缺少 v45 因子表，未运行选股。仍可查看板块内的收盘与大单。")
        res, eligible = _filters(a, frame, body)
        res["scope"] = dict(day=day, kind=board["kind"], name=board["name"], pool=key,
                            total=len(pool), matched=len(frame), eligible=eligible, updated=a.check())
        return res
    except sd.BAD:
        return dict(ok=False, error="板块、日期、因子条件或归档版本不匹配。请从板块全景重新选择，未扩大范围。")
    finally:
        sd.BUSY.release()


def _stocks(a, pool, prices):
    names = sd._optional(sd._names, a, default={})
    flows = [sd._optional(research.money, a, d) for d in a.days[-5:]]
    frame = sd._optional(_factor_rows, a, pool, prices)
    records = {} if frame is None else frame.set_index("ts_code").to_dict("index")
    out = []
    for code in sorted(pool, key=lambda c: (-prices[c][2], c)):
        rec = records.get(code, {})
        net = [research.number(float(s.loc[code])) if s is not None and code in s else None for s in flows]
        c, pct, amt = prices[code]
        avg = research.number(rec.get("ma20"))
        name = names.get(code) or (rec.get("name") if isinstance(rec.get("name"), str) else None)
        out.append(dict(code=code, name=name, price=c, pct=pct, amount=round(amt/1e5, 3),
                        rps=research.number(rec.get("rps120")), net=net[-1],
                        five=math.fsum(net) if None not in net else None,
                        bias=round(100*(c/avg-1), 3) if avg and avg > 0 else None))
    return out


def _chain(a, name, prices):
    from app.strategy.tech_chain import _CHAIN_BY_NAME, _to_ts, chain_names
    options = chain_names()
    if not name:
        return dict(options=options)
    from app.web.close_focus import _headlines, layer_detail
    layers = _CHAIN_BY_NAME[name]["layers"]
    groups = []
    pool = set()
    for layer in layers:
        codes = {_to_ts(c) for node in layer["nodes"] for _, c in node["leaders"]}
        pool |= codes
        groups.append((layer["layer"], codes))
    stocks = _stocks(a, pool.intersection(prices), prices)
    rows = []
    for config, (title, codes) in zip(layers, groups):
        parts = [x for x in stocks if x["code"] in codes]
        n = len(parts)
        complete = n >= .9*len(codes) and n > 0
        rows.append(dict(title=title, total=len(codes), count=n,
                         nodes=[node["name"] for node in config["nodes"]],
                         pct=math.fsum(x["pct"] for x in parts)/n if complete else None,
                         up=sum(x["pct"] > 0 for x in parts),
                         net=math.fsum(x["net"] for x in parts)
                         if complete and all(x["net"] is not None for x in parts) else None,
                         leaders=parts[:3], detail=layer_detail(parts,len(codes))))
    names = {s["code"]:s["name"] for s in stocks}
    headlines = sd._optional(_headlines,a,groups,names)
    return dict(name=name, options=options, layers=rows, total=len(pool), matched=len(stocks),
                headlines=headlines)


CAPITAL = ("margin_balance", "margin_buy_ratio", "mainflow_total", "northbound_turnover", "float_release")


def _capital(root, day, span):
    _require(span in (7, 30, 90) and not root.is_symlink())
    end = datetime.strptime(day, "%Y%m%d")
    start = (end-timedelta(days=span-1)).strftime("%Y%m%d")
    path = root/"macro.db"
    stamp = sd.brief._stamp(path)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        records = db.execute("""SELECT trade_date,code,value,as_of,source,ingested_at FROM macro_daily
            WHERE trade_date BETWEEN ? AND ? AND code IN (?,?,?,?,?) AND is_stale=0
            ORDER BY trade_date LIMIT 451""", (start, day, *CAPITAL)).fetchall()
    _require(len(records) <= 450 and sd.brief._stamp(path) == stamp)
    seen = {}
    for trade, key, val, date, src, stamp in records:
        if not (type(date) is str and type(trade) is str and len(date)==len(trade)==8
                and src and start <= date <= trade <= day and research.number(val) is not None
                and sd._optional(datetime.strptime, date, "%Y%m%d")
                and sd._optional(datetime.strptime, trade, "%Y%m%d")):
            continue
        if key != "mainflow_total" and val < 0:
            continue
        seen.setdefault(date, {})[key] = dict(value=val, panel=trade, source=src, updated=stamp)
    return dict(start=start, series=seen)


def _topics(root, now, day, kind, name, detail):
    """The legacy readers call init_db(). This view never opens SQLite in write mode."""
    _require(kind in ("industry","concept") and not root.is_symlink())
    dbpath = root / "theme_heat.db"
    version = sd.brief._stamp(dbpath)
    with closing(sqlite3.connect(dbpath.resolve().as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not day and not detail:
            day = db.execute("SELECT max(trade_date) FROM theme_heat_all_in_one WHERE theme_type=? AND trade_date<=?",
                             (kind,(now-timedelta(hours=15)).strftime("%Y%m%d"))).fetchone()[0]
        _require(day and len(day)==8 and day.isascii() and day.isdigit() and
                 day+"150000" <= now.strftime("%Y%m%d%H%M%S"))
        datetime.strptime(day,"%Y%m%d")
        if not detail:
            rows = db.execute("""SELECT theme_name,heat_score,money_flow_3d,pct_chg_3d,trend
                FROM theme_heat_all_in_one WHERE trade_date=? AND theme_type=?
                ORDER BY heat_score DESC, theme_name LIMIT 3001""",(day,kind)).fetchall()
            _require(len(rows)<=3000 and len({r["theme_name"] for r in rows})==len(rows))
            env = sd._optional(db.execute,"SELECT * FROM market_env WHERE trade_date=?", (day,))
            env = env.fetchone() if env is not None else None
            data = dict(rows=[dict(r) for r in rows], available=bool(rows), env=dict(env) if env else None)
        else:
            _require(isinstance(name,str) and 0<len(name)<=120)
            args = day,kind,name
            where = " WHERE trade_date=? AND theme_type=? AND theme_name=? LIMIT 2"
            rows = db.execute("SELECT * FROM theme_heat_all_in_one"+where,args).fetchall()
            _require(len(rows)==1)
            query = sd._optional(db.execute,"SELECT * FROM theme_llm"+where,args)
            llm = query.fetchall() if query is not None else []
            opinion = dict(llm[0]) if len(llm)==1 else None
            if opinion:
                for k in ("news_evidence","enter_conditions","falsify_conditions","factor_explain","web_sources"):
                    value=opinion.get(k)
                    items=sd._optional(json.loads,value) if isinstance(value,str) and len(value)<=65536 else None
                    opinion[k]=items if isinstance(items,list) else []
            data = dict(data=dict(rows[0]),llm=opinion)
    _require(sd.brief._stamp(dbpath)==version)
    return dict(ok=True,date=day,version=str(version[3]),checked=now.isoformat(timespec="seconds"),**data)


def _verify_flow(root, now, day, kind, name, row):
    """Older theme tables can sum just the available rows. Require a balanced panel."""
    days, versions = sd._sessions(root, now, day)
    a = research.Archive(root, now, days)
    a.versions.update(versions)
    prices = sd._prices(a)
    pool, _ = _members(a, kind, name, prices)
    count = row.get("sample_count")
    _require(research.number(count) == len(pool))
    nets = []
    for d in days[-3:]:
        money = research.money(a, d)
        _require(pool.issubset(money.index))
        nets.append(math.fsum(float(money.at[c]) for c in sorted(pool)))
    actual = math.fsum(nets)
    _require(abs(actual-row["money_flow_3d"]) <= .00501 and
             abs(nets[-1]-row["money_flow_1d"]) <= .00501)
    return dict(n=len(pool), today=nets[-1], prior=math.fsum(nets[:-1]), three=actual, updated=a.check())


def workspace(root, day, view, kind, name, span, now=None):
    now = now or datetime.now(research.SHANGHAI)
    if view in ("topics","opinion"):
        try:
            result = _topics(root,now,day,kind,name,view=="opinion")
            if view=="opinion" and sd.BUSY.acquire(blocking=False):
                try:
                    result["verified"] = sd._optional(_verify_flow, root, now, day, kind, name, result["data"])
                finally:
                    sd.BUSY.release()
            return result
        except sd.BAD:
            return dict(ok=False,error="主题档案缺失、正在写入或日期不符，请稍后复核。")
    if not sd.BUSY.acquire(blocking=False):
        return dict(ok=False, error="板块研究正在计算，请稍后再查。")
    try:
        _require(len(day)==8 and day.isascii() and day.isdigit() and day+"150000" <= now.strftime("%Y%m%d%H%M%S"))
        if view == "capital":
            from app.web.close_focus import events
            data = sd._optional(_capital,root,day,span)
            samples = sd._optional(events,root,day,span,now)
            _require(data is not None or (samples and any(g["checked"] for g in samples["groups"].values())))
            data = dict(data or {"series":{},"start":samples["start"]}, events=samples)
        else:
            if view == "wave":
                from app.web.close_panels import _archive, _swing
                a = sd._optional(_archive, root, now, day, 41)
                if a is not None:
                    daily = sd._optional(_swing, a)
                    return dict(ok=True, day=day, days=a.days, daily=daily, updated=a.check(),
                                checked=now.isoformat(timespec="seconds"))
            days, versions = sd._sessions(root, now, day)
            a = research.Archive(root, now, days)
            a.versions.update(versions)
            if view == "wave":
                return dict(ok=True, day=day, days=days[-120:], updated=a.check(),
                            checked=now.isoformat(timespec="seconds"))
            prices = sd._prices(a)
            if view == "focus":
                from app.web.close_focus import focus
                data = focus(a, prices, kind, name)
            elif view == "matrix":
                pool, key = _members(a, kind, name, prices)
                origin = "申万二级" if kind=="industry" else a.member_origins.get(name,"同周概念")
                data = dict(pool=key, name=name, kind=kind, source=origin, stocks=_stocks(a, pool, prices))
            elif view == "chain":
                data = _chain(a, name, prices)
            else:
                raise ValueError()
            data["updated"] = a.check()
        return dict(ok=True, day=day, checked=now.isoformat(timespec="seconds"), **data)
    except sd.BAD:
        return dict(ok=False, error="该日期缺少通过核验的档案或精确映射，未借用其他日期或近似主题。")
    finally:
        sd.BUSY.release()
