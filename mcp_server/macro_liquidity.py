"""Fixed, no-argument macro projection. Only the website reads its existing DB."""
from datetime import datetime
import inspect
import json
import math
import os
import subprocess

from mcp_server import freshness
from mcp_server.p0_preview import SHANGHAI

TOOL = "research_macro_liquidity"
GRANT = "macro_liquidity"
# code -> label, level unit, change unit, actual source, reporting lag in panel days
FIELDS = {
    "fdr007": ("存款类机构7天回购定盘", "%", "BP", "akshare:repo_rate_hist", 0),
    "shibor_3m": ("三个月 Shibor", "%", "BP", "tushare:shibor", 0),
    "margin_balance": ("三所融资余额", "亿元", "亿元", "tushare:margin+daily_basic", 1),
    "margin_buy_ratio": ("融资买入占比", "%", "百分点", "tushare:margin+daily_basic", 1),
    "turnover_total": ("沪深成交额", "亿元", "亿元", "tushare:index_daily(综指)", 0),
    "adv_dec_ratio": ("上涨与下跌家数比", "倍", "倍", "internal:market_sentiment", 0),
    "median_ret": ("涨跌幅中位数", "%", "百分点", "internal:market_sentiment", 0),
    "limit_down_cnt": ("跌停家数", "家", "家", "internal:market_sentiment", 0),
    "usdcnh": ("美元兑离岸人民币", "人民币/美元", "人民币/美元", "tushare:fx_daily", 0),
    "vix": ("VIX", "点", "点", "tencent:qt.gtimg.cn", 0),
}
TERMS = ("001", "007", "014")
NOTE = ("按网站最近已收盘日对照资金价格、滞后融资与股市参与度。变动为当前减前1/5/20个面板日，"
        "利率变化单位BP。成交额不含北交所，均值剔除本日。融资买入占比为三所买入额/沪深成交额。"
        "涨跌家数比不含平盘、封顶20倍。FR−FDR为同日同批上午定盘利差，非全天加权R−DR。"
        "时间为北京时间，写入时间不代表首次发布时间。缺项不补零。")


def _snapshot(con, day, calculate):
    """On-site only. Use the pure calculation with the read-only connection."""
    enabled = {r[0] for r in con.execute("SELECT code FROM metric_meta WHERE enabled=1")}
    allowed = set(FIELDS) | {p+t for p in ("fr", "fdr") for t in TERMS}
    result = calculate(con, day, enabled & allowed)
    if not result.get("ok") or result["date"] != day or result["days"][-1] != day:
        raise ValueError
    days = [r[0] for r in con.execute(
        "SELECT DISTINCT trade_date FROM macro_daily WHERE trade_date<=? ORDER BY trade_date DESC LIMIT 22",
        (day,))]
    if not days or days[0] != day:
        raise ValueError
    rows = {}
    for code in enabled & allowed:
        sql = ("SELECT trade_date, value, source, as_of, is_stale, source_run_id, ingested_at "
               "FROM macro_daily WHERE code=? AND trade_date BETWEEN ? AND ?")
        for r in con.execute(sql, (code, days[-1], day)):
            rows[code, r["trade_date"]] = r

    def usable(code, i, source, lag):
        if i+lag >= len(days):
            return None
        row = rows.get((code, days[i]))
        if (row and row["as_of"] == days[i+lag] and row["source"] == source
                and row["is_stale"] == 0 and type(row["value"]) in (int, float)
                and math.isfinite(row["value"])):
            return row
        return None

    items = {}
    for code, (_, _, _, source, lag) in FIELDS.items():
        row = usable(code, 0, source, lag)
        entry = result["metrics"][code]
        if row is None or entry["value"] is None or entry["value"] != row["value"]:
            continue
        deltas = [entry["delta"][str(n)] if usable(code,n,source,lag) else None
                  for n in (1,5,20)]
        items[code] = [row["as_of"], row["ingested_at"], entry["value"], *deltas]
    vs = []
    for n in (5,20):
        ok = ("turnover_total" in items and all(usable("turnover_total",i,FIELDS["turnover_total"][3],0)
                                               for i in range(1,n+1)))
        vs.append(result["metrics"]["turnover_total"].get("vs"+str(n)) if ok else None)
    pairs = {}
    for term in result["terms"]:
        t = term["term"]
        if t not in TERMS:
            continue
        a,b = (usable(p+t,0,"akshare:repo_rate_hist",0) for p in ("fr","fdr"))
        if (a and b and a["source_run_id"] and a["source_run_id"] == b["source_run_id"]
                and min(a["value"],b["value"]) > 0
                and round(100*(a["value"]-b["value"]),6) == term["value"]):
            pairs[t] = [term["value"], max(a["ingested_at"],b["ingested_at"])]
    return dict(items=items, vs=vs, pairs=pairs, prior=days[1] if len(days)>1 else None)


def _site():
    from pathlib import Path
    import sqlite3
    import time
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.macro.explain import read_liquidity
    from mcp_server.factor_screen_preview import cached_session
    cache = Path("data_cache")
    path = cache/"macro.db"
    tz = ZoneInfo("Asia/Shanghai")

    def version():
        if path.is_symlink() or not path.is_file():
            raise ValueError
        for ext in ("-wal","-journal"):
            side = path.with_name(path.name+ext)
            if side.is_symlink() or (side.exists() and side.stat().st_size):
                raise ValueError
        st = path.stat()
        return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size

    start = datetime.now(tz)
    trading, target = cached_session(cache, start)
    if trading is None or not target:
        raise ValueError
    before = version()
    con = sqlite3.connect("file:data_cache/macro.db?mode=ro&immutable=1", uri=True, timeout=0)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA temp_store=MEMORY")
        end = time.monotonic()+2
        con.set_progress_handler(lambda: int(time.monotonic()>end), 10000)
        con.execute("BEGIN")
        latest = con.execute("SELECT MAX(trade_date) FROM macro_daily WHERE trade_date<=?",(target,)).fetchone()[0]
        out = _snapshot(con,target,read_liquidity) if latest == target else {}
    finally:
        con.close()
    now = datetime.now(tz)
    if (version()!=before or start.date()!=now.date() or
            cached_session(cache,now)!=(trading,target)):
        raise ValueError
    return dict(out, day=latest, target=target, trading=trading, checked=now.isoformat(timespec="seconds"))


def program():
    # No part of this program or command is derived from tool input.
    return ("import math,json\nFIELDS="+repr(FIELDS)+"\nTERMS="+repr(TERMS)+"\n"+
            inspect.getsource(_snapshot)+"\n"+inspect.getsource(_site)+
            "\nprint(json.dumps(_site(),allow_nan=False))\n").encode()


def collect():
    from mcp_server.ssh_tunnel import SITE_TARGET
    from mcp_server.tunnel import control
    if "CONTROL_PLANE_API_KEY" in os.environ:
        raise PermissionError
    args = ["/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
            "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
            "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no", SITE_TARGET,
            "cd ~/astock-agent && OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "
            "ARROW_NUM_THREADS=1 nice -n 10 .venv/bin/python -B -"]
    proc = subprocess.run(args,input=program(),capture_output=True,timeout=18,
                          env=dict(control.CLEAN,HOME=str(control.HOME)))
    if proc.returncode or not 0 < len(proc.stdout) <= 8192:
        raise ValueError("Macro snapshot unavailable")
    return json.loads(proc.stdout)


def _date(raw):
    d = datetime.strptime(raw, "%Y%m%d").date()
    if d.strftime("%Y%m%d") != raw:
        raise ValueError
    return d


def _number(x):
    return type(x) in (int,float) and math.isfinite(x) and abs(x)<1e12


def _stamp(s, day, checked):
    d = datetime.strptime(s,"%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI)
    if d.date() < day or d > checked:
        raise ValueError
    return d.isoformat(timespec="seconds")


def project(raw, now):
    """Rebuild the result from typed values. No DB text, report, or history passes through."""
    now = now.astimezone(SHANGHAI)
    checked = datetime.fromisoformat(raw["checked"]).astimezone(SHANGHAI)
    target = _date(raw["target"])
    trading = raw["trading"]
    if (type(trading) is not bool or checked.date()!=now.date()
            or checked.isoformat(timespec="seconds") != raw["checked"]
            or not -2 <= (now-checked).total_seconds() <= 30 or target > now.date()
            or (target == now.date()) != (trading and now.hour >= 15)):
        raise ValueError
    day = _date(raw["day"]) if raw["day"] else None
    valid = freshness.observation("daily",now=now,required_day=target.isoformat(),
                                  actual_day=day.isoformat() if day else None)
    out = dict(data_kind="REAL", live=False, source="Web macro_daily · read_liquidity",
               trade_date=target.isoformat(), checked_at=checked.isoformat(timespec="seconds"),
               session=freshness.session_evidence(now,trading), freshness=valid, available=False)
    if not valid["usable"]:
        return dict(out, reason="目标收盘日宏观分区尚未就绪，未采用旧值。")
    prior = _date(raw["prior"]) if raw["prior"] else None
    if prior and prior>=target:
        raise ValueError
    items = {}
    for code,(name,unit,delta_unit,source,lag) in FIELDS.items():
        try:
            asof,stamp,value,*changes = raw["items"][code]
            actual = _date(asof)
            if (actual != (prior if lag else target) or not _number(value) or len(changes)!=3
                    or any(x is not None and not _number(x) for x in changes)
                    or (code=="adv_dec_ratio" and not 0<=value<=20)
                    or (code=="limit_down_cnt" and (value<0 or int(value)!=value))
                    or (code in ("turnover_total","margin_balance","usdcnh","vix","fdr007") and value<=0)):
                continue
            items[code] = dict(name=name,unit=unit,source=source,as_of=actual.isoformat(),
                               updated_at=_stamp(stamp,target,checked),value=value,
                               delta_unit=delta_unit,changes=dict(zip(("1","5","20"),changes)))
        except (TypeError,ValueError,KeyError,OverflowError):
            continue
    if "turnover_total" in items and type(raw.get("vs")) is list and len(raw["vs"])==2:
        items["turnover_total"]["vs_prior_mean_pct"] = {
            n: x if _number(x) else None for n,x in zip(("5","20"),raw["vs"])}
    spreads = {}
    for term in TERMS:
        try:
            value, stamp = raw["pairs"][term]
            if _number(value):
                spreads[term] = dict(bp=value,updated_at=_stamp(stamp,target,checked))
        except (TypeError,ValueError,KeyError,OverflowError):
            continue
    return dict(out,available=bool(items or spreads), metrics=items, spreads=spreads,
                coverage=dict(fields=len(items),total=len(FIELDS),paired=len(spreads),terms=len(TERMS)),
                missing=[k for k in FIELDS if k not in items],
                unpaired=[t for t in TERMS if t not in spreads],
                spread_source="akshare:repo_rate_hist · FR−FDR · BP", notice=NOTE)
