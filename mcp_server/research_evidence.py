"""Local-only studies. Never exported by either MCP server or the website overlay.
Inputs are injected, bounded copies. No provider, network, WAL reader or task runner.
"""
from datetime import datetime

import pandas as pd

from mcp_server.batch_output import _name, _number, _require, symbols_for
from mcp_server.p0_preview import market_state, SHANGHAI


def _date(d):
    _require(type(d) is str and len(d) == 8)
    return datetime.strptime(d, "%Y%m%d").date()


def _kind(frame):
    kind = frame.attrs["data_kind"]
    _require(kind in {"MOCK", "REAL_LOCAL_CACHE"} and frame.columns.is_unique)
    return kind


def intraday_rotation(frames, now, *, trade_day):
    """One continuous window with unchanged constituents and paired money fields."""
    from mcp_server.research_preview import _trajectory
    _require(trade_day is True and 4 <= len(frames) <= 64)
    phase = market_state(now, trade_day)["clock_phase"]
    _require(phase in {"continuous_am","continuous_pm"})
    reference = frames[0]
    _require(reference["data_kind"] in {"MOCK","REAL_LOCAL_CACHE"}
             and 2 <= len(reference["net_yi"]) <= 300 and reference["pair_version"])
    entries = []
    for row in frames:
        t = row["sample_at"]
        _require(row["source"] == "L1_paired" and row["data_kind"] == reference["data_kind"]
                 and row["pair_version"] == reference["pair_version"]
                 and row["net_yi"].keys() == reference["net_yi"].keys()
                 and all(_number(x) for x in row["net_yi"].values())
                 and market_state(t, True)["clock_phase"] == phase
                 and 0 <= (now-t).total_seconds() <= 1800
                 and 0 <= (t-row["oldest_flow_at"]).total_seconds() <= 75
                 and market_state(row["oldest_flow_at"], True)["clock_phase"] == phase)
        entries.append((t.timestamp(), row["net_yi"]))
    rows = [_trajectory(entries, _name(name), now.timestamp()) for name in reference["net_yi"]]
    _require(all(row["complete_samples"] for row in rows))
    rows.sort(key=lambda r: (-r["change_net_yi"],r["industry"]))
    return dict(data_kind=reference["data_kind"], source="L1_paired", groups=len(rows),
                improved=sum(r["change_net_yi"] > 0 for r in rows),
                improving_but_negative=sum(r["change_net_yi"] > 0 and r["last_net_yi"] < 0 for r in rows),
                most_improved=[r for r in rows if r["change_net_yi"]>0][:5],
                most_reduced=[r for r in reversed(rows) if r["change_net_yi"]<0][:5],
                note="同口径同样本窗口，主动净额估算，仅表示所示时段变化，不推断资金去向。")


def margin(code, days, balances, daily, basic):
    """Existing margin_watch logic supplied strictly matching, closed observations."""
    from app.strategy.margin_watch import margin_profile, _WIN
    kind = _kind(balances)
    _require(kind == _kind(daily) == _kind(basic) and symbols_for([code], set()) == [code]
             and len(days) == _WIN+1 and sorted(set(days)) == days and all(_date(d).weekday()<5 for d in days))
    for df, keys, wanted in ((balances,"rzye rzmre rqye",days), (daily,"close amount",days),
                             (basic,"circ_mv",days[-1:])):
        _require(df.trade_date.tolist() == wanted and df.ts_code.tolist() == [code]*len(wanted))
        for key in keys.split():
            _require(all(_number(x) and x >= 0 for x in df[key].tolist()))
    _require((daily.close > 0).all() and daily.amount.iloc[-1]>0 and balances.rzye.iloc[0]>0
             and basic.circ_mv.iloc[0]>0)

    class Cached:
        def get_margin_detail(self, symbol):
            _require(symbol == code)
            return balances

        def get_stock_daily(self, symbol, start, end):
            _require(symbol == code and end == days[-1] and start <= days[0])
            return daily

        def get_daily_basic(self, day):
            _require(day == days[-1])
            return basic

    result = margin_profile(code, Cached(), win=_WIN)
    for key in ("crowd", "price_chg", "buy_ratio", "rzye_chg"):
        _require(result.get(key) is not None and _number(float(result[key])))
        result[key] = float(result[key])
    _require(result["date"] == days[-1] and 0 <= result["buy_ratio"] <= 100)
    return dict(data_kind=kind, source="margin_watch", balance_date=days[-1], start=days[0],
                symbol=code, stock_pct=result["price_chg"], financing_pct=result["rzye_chg"],
                financing_to_float_pct=result["crowd"], financing_buy_share_pct=result["buy_ratio"],
                lending_balance_change_yi=round(float(balances.rqye.iloc[-1]-balances.rqye.iloc[0])/1e8, 4),
                note="融资及融券余额滞后，股价和流通市值截至同一余额日期。")


def macro(panel, meta, day, *, now):
    """Recompute only from a supplied panel with explicit publication and due times."""
    from app.macro.compute import layer_scores
    from app.macro.store import LAYERS
    kind = _kind(panel)
    _require(0 < len(panel) <= len(meta) <= 512 and panel.code.is_unique and now.tzinfo
             and _date(day) <= now.astimezone(SHANGHAI).date()
             and panel.trade_date.tolist() == [day] * len(panel) and set(panel.code) <= meta.keys())
    _require(all(m["freq"] in ("daily","weekly","monthly") and m["layer"] in LAYERS
                 and m["direction"] in (-1,0,1) and _number(m["weight"]) and m["weight"] >= 0
                 for m in meta.values()))
    ready = []
    for r in panel.itertuples():
        ready.append(bool(r.is_stale == 0 and _number(r.value) and _number(r.pctile)
                          and 0 <= r.pctile <= 100 and _date(r.as_of) <= _date(day)
                          and r.released_at.tzinfo and r.due_at.tzinfo
                          and _date(r.as_of) <= r.released_at.astimezone(SHANGHAI).date() <= _date(day)
                          and r.released_at <= now < r.due_at))
    clean = panel.loc[ready]
    _require(not clean.empty)
    scores = layer_scores(clean, meta)
    return dict(data_kind=kind, source="macro.compute.layer_scores", day=day,
                excluded=len(panel)-len(clean), layers=scores.astype(object).where(scores.notna(),None).to_dict("records"),
                note="已公布且有效的严格子样本，剔除沿用值，网站原展示可能计入部分沿用值。")


def news_risk(frame, *, start, end, now):
    """Review keyword counts within the stated window, never return text or names."""
    from app.strategy.news_guard import _RISK_KEYWORDS
    kind = _kind(frame)
    _require(0 < len(frame) <= 2000 and all(t.tzinfo for t in (start,end,now))
             and end <= now and 0 < (end-start).total_seconds() <= 86400)
    unique = set()
    for title, when in frame[["标题","发布时间"]].itertuples(index=False,name=None):
        _require(isinstance(when,datetime) and when.tzinfo and when <= now)
        if start < when <= end:
            _require(type(title) is str and 0 < len(title.strip()) <= 8000)
            unique.add(" ".join(title.split()))
    _require(unique)
    hits = {term: sum(term in title for title in unique) for term in _RISK_KEYWORDS}
    return dict(data_kind=kind, source="website news_guard keywords", sample=len(unique),
                start=start.isoformat(), end=end.isoformat(),
                flagged=sum(any(k in t for k in _RISK_KEYWORDS) for t in unique),
                terms=sorted((k for k in hits if hits[k]),key=lambda k:(-hits[k],k))[:5],
                note="去重标题关键词只用于发现线索，不能确认事件属实、个股归因或新闻覆盖完整。")


def factor_history(report, factor, sessions, *, data_kind):
    """Read an existing evaluation only. No historical factor backfill."""
    from app.backtest import factor_efficacy as site
    _require(data_kind in {"MOCK","REAL_LOCAL_CACHE"} and factor in dict(site.STUDY_FACTORS)
             and report["ok"] is True and 11 <= len(sessions) <= 600
             and sessions == sorted(set(sessions)) and all(_date(d).weekday()<5 for d in sessions)
             and report["end"] == sessions[-1])
    meta = report["meta"]
    start, end = meta["date_range"].split("→")
    periods = meta["n_periods"]
    _require(start in sessions and end == sessions[-1] and type(periods) is int and periods > 0
             and meta["step"] == site.STEP and meta["horizons"] == list(site.HORIZONS)
             and meta["quantiles"] == site.QUANTILES and meta["min_periods"] == site.MIN_PERIODS
             and meta["min_circ_mv"] == site.MIN_CIRC_MV
             and sessions.index(start)+(periods-1)*site.STEP + max(site.HORIZONS) < len(sessions))
    rows = [r for r in report["rows"] if r["factor"] == factor]
    _require(len(rows)==1)
    stats = {}
    for h in site.HORIZONS:
        item = rows[0][f"h{h}"]
        n = item["n"]
        _require(type(n) is int and 0 <= n <= periods)
        stats[h] = dict(periods=n, sufficient=n>=site.MIN_PERIODS)
        if n >= site.MIN_PERIODS:
            numbers = {k:item[k] for k in ("mean_ic","ic_ir","ic_win","spread")}
            _require(all(_number(x) for x in numbers.values())
                     and abs(numbers["mean_ic"])<=1 and 0<=numbers["ic_win"]<=100)
            stats[h].update(numbers)
    return dict(data_kind=data_kind, source="factor_efficacy", start=start, end=end, factor=factor,
                horizons=stats, note="历史横截面相关性与分层价差，不是组合回测。缓存无法独立证明当时逐项已知。")


def resonance(records, levels, financials, *, day, data_kind):
    """Site scoring only; keep breakdown and sample, discard names, notes and free text."""
    from app.strategy.resonance import score_resonance
    _require(data_kind in {"MOCK","REAL_LOCAL_CACHE"} and 1 <= len(records) <= 10000
             and _date(day).weekday()<5 and len({r["ts_code"] for r in records})==len(records))
    for r in records:
        code = r["ts_code"]
        symbols_for([code], set())
        lv, fin = levels[code], financials[code]
        _require(r["trade_date"]==lv["trade_date"]==day and _date(fin["ann_date"])<=_date(day)
                 and all(_number(v) for v in (r["theme_heat"],r["inst_net_yi"],fin["roe"],fin["yoy"]))
                 and lv["position"]["state"] in ("in","watch","far","below"))
    rows = score_resonance(sorted(records,key=lambda r:r["ts_code"]),levels,financials)
    return dict(data_kind=data_kind, day=day, source="resonance.score_resonance", scope=len(rows),
                top=[dict(code=r["ts_code"], hits=r["resonance"], position=r["entry_state"],
                          evidence={k:v["hit"] for k,v in r["dims"].items()}) for r in rows[:5]],
                note="仅在输入的完整候选池内比较同日共振。维度相关性未排除，得分不代表胜率。")
