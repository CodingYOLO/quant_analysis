"""龙虎榜营业部观察。只消费本次已读取的 top_inst 和证券映射，不访问远端或个人名单。"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import datetime

import pandas as pd

from app.strategy.lhb_seats import classify_seat


def _period(reason):
    if re.search(r"累计|连续|期间|区间|(?:[二三四五六七八九十]|[2-9]|\d{2,})个交易日|多日", reason):
        return "window"
    if re.search(r"^日|[单当首一]日|交易日内|单个交易日", reason):
        return "day"
    return "unknown"


def _amount(value):
    if pd.api.types.is_bool(value):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return round(n, 2) if math.isfinite(n) else None


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _totals(rows):
    """买卖任一边未列，仍可单独使用披露净值，绝不把未列填零。"""
    result = {}
    for k in ("buy", "sell", "net"):
        values = [r[k] for r in rows]
        result[k] = (round(math.fsum(values), 2) if values and
                     all(x is not None for x in values) else None)
    return result


def seat_watch(frame, day, names, industries, keep):
    """按股票和披露窗口分开统计。金额原单位元，净额只合并各席位可核实的披露记录。"""
    required = {"trade_date", "ts_code", "exalter", "reason", "net_buy"}
    if frame is None or frame.empty or not required.issubset(frame.columns):
        return {"available": False, "why": "未取得完整席位披露"}
    try:
        ok = datetime.strptime(day, "%Y%m%d").strftime("%Y%m%d") == day
    except (ValueError, TypeError):
        ok = False
    if not ok or not frame.trade_date.astype(str).eq(day).all():
        return {"available": False, "why": "席位日期与所选日不一致"}
    groups = defaultdict(dict)
    reasons = defaultdict(set)
    conflicts = set()
    skipped = duplicates = missing = 0
    for r in frame.to_dict("records"):
        code = _text(r["ts_code"])
        if not re.fullmatch(r"(?:6\d{5}\.SH|[03]\d{5}\.SZ|(?:[48]\d{5}|920\d{3})\.BJ)", code):
            skipped += 1
            continue
        if not keep(code):
            skipped += 1
            continue
        name, reason = _text(r["exalter"]), _text(r["reason"])
        period = _period(reason)
        # 不把不同累计区间及不明区间相加。日榜同一席位重复披露按金额核对。
        key = (code, period, "" if period == "day" else reason)
        if not name:
            missing += 1
            conflicts.add(key)
            continue
        style = classify_seat(name)
        if style["type"] not in {"inst", "hot"}:
            continue
        if reason:
            reasons[key].add(reason)
        buy, sell, net = (_amount(r.get(k)) for k in ("buy", "sell", "net_buy"))
        if (buy is not None and buy < 0) or (sell is not None and sell < 0):
            conflicts.add(key)
            buy = sell = net = None
        if buy is not None and sell is not None:
            if net is None:
                net = round(buy - sell, 2)
            elif abs(buy - sell - net) > 0.011:
                conflicts.add(key)
                net = None
        if net is None:
            missing += 1
        side = str(r.get("side")) if str(r.get("side")) in ("0", "1") else ""
        sig = (name, buy, sell, net)
        bucket = groups[key]
        if sig in bucket:
            duplicates += 1
            if style["type"] == "inst" and (not side or side in bucket[sig]["sides"]):
                # 同侧多笔匿名同额记录，不能可靠拆分不同账户。
                conflicts.add(key)
            bucket[sig]["sides"].add(side)
            continue
        if style["type"] == "hot" and any(s[0] == name for s in bucket):
            conflicts.add(key)
        bucket[sig] = {"office": name, "kind": style["type"], "group": style["nickname"],
                       "buy": buy, "sell": sell, "net": net, "sides": {side}}
    items = []
    for key, bucket in groups.items():
        code, period, _ = key
        hot = [v for v in bucket.values() if v["kind"] == "hot"]
        inst = [v for v in bucket.values() if v["kind"] == "inst"]
        if not hot:
            continue
        for row in hot:
            row.pop("sides")
        hot.sort(key=lambda r: (-abs(r["net"] or 0), r["office"]))
        item = {"code": code, "name": _text(names.get(code)) or code,
                "industry": _text(industries.get(code)), "period": period,
                "reasons": sorted(reasons[key]), "offices": hot,
                "conflict": key in conflicts, "inst_count": len(inst)}
        item["hot"] = _totals([] if item["conflict"] else hot)
        item["inst"] = _totals([] if item["conflict"] else inst)["net"]
        items.append(item)
    items.sort(key=lambda x: (x["period"] != "day", -abs(x["hot"]["net"] or 0), x["code"]))
    return {"available": True, "date": day, "source": "TuShare top_inst",
            "rows": len(frame), "skipped": skipped, "duplicates": duplicates,
            "missing": missing, "stocks": len({i["code"] for i in items}), "items": items}
