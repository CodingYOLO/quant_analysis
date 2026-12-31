"""收盘观察。复用两张日表，不读行情，不修改原榜、因子、缓存或策略。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import isfinite

import pandas as pd


def aligned_rows(frame, date: str):
    """逐行验证业务日、标识与唯一性。重复代码的所有行均不采信。"""
    if "trade_date" not in frame or "ts_code" not in frame:
        return pd.Series(False, index=frame.index)
    code = frame["ts_code"].astype("string").str.strip()
    day = frame["trade_date"].astype(str).str.replace("-", "", regex=False)
    return (day.eq(date) & code.notna() & code.ne("") & ~code.duplicated(keep=False)).fillna(False)


def _state(net, prev):
    if net is None:
        return "净额缺失"
    if prev is None:
        return "前值待核"
    if not net:
        return "净额约为零"
    if not prev:
        return "前值约为零"
    if net < 0:
        if prev > 0:
            return "由正转负"
        return "流出收窄" if net > prev else ("流出扩大" if net < prev else "两日净流出")
    if prev < 0:
        return "由负转正"
    return "流入增加" if net > prev else ("流入减少" if net < prev else "两日净流入")


def _classify(net, prev, price, breadth, benchmark, theme):
    """按显示精度分组。未知、转正、连续流入和缩量不能互相替代。"""
    if None in (net, prev, price):
        return "unknown", "两日净额或当日涨幅未核齐"
    if net < 0:
        if price > 0:
            return "risk", "价涨但当日仍为净流出"
        if prev < net:
            return "repair", "流出放缓，仍未转正"
        return "risk", "净额为负且价格未走强"
    if not net:
        return "wait", "当前精度下净额接近零"
    if prev <= 0:
        return "repair", "仅一天为正，等待延续"
    if price <= 0:
        return "wait", "两日净流入，价格未跟上"
    if not theme and breadth <= 0.5:
        return "wait", "上涨未过半，防少数股拉动"
    if not theme and breadth < benchmark:
        return "wait", "上涨占比低于行业样本整体"
    if net < prev:
        return "wait", "价格上涨，但净流入减少"
    return "focus", "两日为正且未减弱，概念走高" if theme else "两日为正且未减弱，涨势有广度"


def attach_watch(rows, date, previous, prior_date, *, theme=False, as_of=None,
                 prior_sample=None, prior_price=None):
    """为原榜添加独立观察依据。prior_date 必须来自含目标交易日的最近两个开市日。"""
    now = as_of or datetime.now(timezone(timedelta(hours=8)))
    today = now.strftime("%Y%m%d")
    closed = date < today or (date == today and now.hour >= 15)
    matched = bool(prior_date and prior_date < date)
    if not theme:
        valid = [r for r in rows if r["price_ok"]]
        n = sum(r["count"] for r in valid)
        up = sum(r["up"] for r in valid)
    else:
        up = n = 0
    benchmark = up / n if n else 0
    paired = 0
    for r in rows:
        key = (r["code"], r["concept"]) if theme else r["industry"]
        prev = previous.get(key) if matched else None
        net = r["net_amount" if theme else "main_flow"] if r["flow_ok"] else None
        price = r["pct_chg"] if r["price_ok"] else None
        breadth = r["up"] / r["count"] if not theme and r["price_ok"] else None
        if prev is not None and not isfinite(prev):
            prev = None
        group, reason = _classify(net, prev, price, breadth, benchmark, theme)
        detail = {}
        if matched and not theme and breadth is not None and key in (prior_sample or {}):
            old_up, old_n = prior_sample[key]
            change = round(100 * (breadth - old_up / old_n), 1)
            detail.update(old_up=old_up, old_n=old_n, breadth_change=change)
            if group == "focus" and change < 0:
                group, reason = "wait", "净流入未减，但上涨占比回落"
        if matched and theme and key in (prior_price or {}) and price is not None:
            old_pct = prior_price[key]
            detail.update(old_pct=old_pct)
            if group == "focus" and old_pct > price:
                reason = "两日流入未减，但涨幅收窄"
            elif group == "focus" and old_pct <= 0:
                reason = "两日流入未减，价格刚转涨"
        if not closed:
            group, reason = "unknown", "所选交易日尚未收盘"
        elif r.get("exclude"):
            group, reason = "excluded", r["exclude"]
        elif group != "unknown":
            paired += 1
        r["watch"] = dict(group=group, reason=reason, state=_state(net, prev), prior=prev, **detail)
    return dict(prior_date=prior_date if matched else None, closed=closed, paired=paired,
                sample=n, up=up, breadth=round(100 * benchmark, 1) if n else None)


def industry_review(rows, date, prior_date, frames):
    """同股双日比较。缺失整个北交所分区时，两侧统一为沪深，不逐股挑选资金数据。

    两表取行情代码交集后要求每只的两日资金和价格均有效。重复行、局部缺报均阻断该组。
    仅将汇总交给观察区，不把成员数据带进响应或本地缓存。
    """
    if not prior_date or prior_date not in frames or date not in frames:
        return attach_watch(rows, date, {}, None)
    a, b = frames[prior_date], frames[date]

    def missing_bj(df):
        bj = df["ts_code"].str.endswith(".BJ", na=False)
        return bool(bj.any() and not df.loc[bj, "_reported"].any() and
                    df.loc[~bj, "_flow_ok"].any())

    hs_only = missing_bj(a) or missing_bj(b)
    # 仅以行情记录判定共同样本，不能用净额内连接悄悄丢弃局部缺报。
    cols = ["ts_code", "_ind", "pct_chg", "_price_ok", "main", "_flow_ok"]
    old = a[cols].drop_duplicates("ts_code")
    new = b[cols].drop_duplicates("ts_code")
    pair = new.merge(old, on=["ts_code", "_ind"], suffixes=("", "_old"), validate="one_to_one")
    both = len(pair)
    if hs_only:
        pair = pair[pair["ts_code"].str.endswith((".SH", ".SZ"), na=False)]
    pair = pair.assign(up=pair.pct_chg.gt(0), old_up=pair.pct_chg_old.gt(0),
                       ok=pair._flow_ok & pair._flow_ok_old, priced=pair._price_ok & pair._price_ok_old)
    stats = pair.groupby("_ind").agg(
        count=("ts_code", "size"), prices=("priced", "sum"), flows=("ok", "sum"),
        up=("up", "sum"), old_up=("old_up", "sum"), net=("main", "sum"),
        prior=("main_old", "sum"), pct=("pct_chg", "median")).to_dict("index")
    prior_sizes = old["_ind"].value_counts().to_dict()
    comparable, previous, prior_sample = [], {}, {}
    for row in rows:
        name = row["industry"]
        g = stats.get(name)
        n = int(g["count"]) if g else 0
        ok = n >= 3 and g["flows"] == n
        priced = n >= 3 and g["prices"] == n
        item = dict(industry=name, count=n, flow_ok=ok, price_ok=priced,
                    up=int(g["up"]) if priced else None, flow_n=int(g["flows"]) if g else 0,
                    main_flow=round(float(g["net"]), 2) if ok else None,
                    pct_chg=round(float(g["pct"]), 2) if priced else None,
                    full_count=row["count"], old_count=int(prior_sizes.get(name, 0)))
        if ok:
            previous[name] = round(float(g["prior"]), 2)
        if priced:
            prior_sample[name] = (int(g["old_up"]), n)
        comparable.append(item)
    result = attach_watch(comparable, date, previous, prior_date, prior_sample=prior_sample)
    for row, item in zip(rows, comparable):
        watch = item.pop("watch")
        if result["closed"] and item["count"] < 3:
            watch["reason"] = "共同样本不足三只"
        row["watch"] = {**watch, "aligned": item}
    result.update(hs_only=hs_only, omitted_bj=both-len(pair), before=len(old), after=len(new),
                  common=len(pair))
    return result
