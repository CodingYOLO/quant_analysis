"""网站问答的收盘证据。复用既有 v45、交易日历和批量前复权读取，不生成缓存。"""
from __future__ import annotations

import math
import re
import threading
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from app.factors.core import ma
from app.strategy import mcp_p1_local as bars
from mcp_server import v3_history, v3_series
from mcp_server.factor_screen_preview import cached_session, load_existing_factor_cache
from mcp_server.v3_research import Archive, BAD, SHANGHAI

# 仅用于已指定的候选，禁止将排序截面冒充全市场精筛。
_LIMIT = 20
_HISTORY_SLOT = threading.BoundedSemaphore(1)
_FIELDS = {
    "close": "收盘元", "pct_chg": "当日%", "ret5": "5日%", "ret20": "20日%",
    "rps120": "RPS120", "up_excess": "涨时超额点", "down_excess": "跌时超额点",
    "amount_100m": "成交亿元", "turnover_rate": "换手%", "amplitude": "振幅%",
    "amp20": "20日均振幅%", "main_net_amount": "当日大单估算亿元",
    "ma20_slope": "MA20较5日前%", "winner_rate": "获利筹码估算%",
}


def _num(x):
    if x is None or pd.isna(x) or not math.isfinite(float(x)):
        return None
    return round(float(x), 4)


def _cross(frame, window):
    """日线收盘回看。MA5 是当日收盘后的值，不能倒推盘中已知。"""
    frame = frame.reset_index(drop=True)
    count = len(frame)
    if count < 251:
        return {"状态": "历史不足", "连续日数": count, "最少日数": 251}
    short, annual = ma(frame.close, 5), ma(frame.close, 250)
    gap = (short - annual).round(10)
    checked = min(window, count - 250)
    if not (frame.vol.tail(checked + 5) > 0).all():
        return {"状态": "成交量缺失或无成交，不判断触线与缩量"}
    positions = frame.index[(gap.shift(1) <= 0) & (gap > 0) & (frame.index >= count - checked)]
    last = frame.iloc[-1]
    out = {"可核验日数": checked, "MA5": _num(short.iloc[-1]), "MA250": _num(annual.iloc[-1]),
           "前复权收盘": _num(last.close), "前日MA5": _num(short.iloc[-2]), "前日MA250": _num(annual.iloc[-2]),
           "当日低点": _num(last.low), "前20日高点": _num(frame.high.iloc[-21:-1].max()),
           "收盘距MA5%": _num((last.close / short.iloc[-1] - 1) * 100)}
    if not len(positions):
        out["状态"] = "窗口内未上穿" if checked == window else "已查区间未上穿，窗口不全"
        return out
    i = int(positions[-1])
    out.update({"上穿日": frame.trade_date.iloc[i], "距今交易日": count - 1 - i,
                "交叉前MA5/250": [_num(short.iloc[i-1]), _num(annual.iloc[i-1])],
                "交叉日MA5/250": [_num(short.iloc[i]), _num(annual.iloc[i])]})
    if gap.iloc[-1] <= 0:
        out["状态"] = "上穿后已失效"
    elif i == count - 1:
        out["状态"] = "当日上穿，尚无后续回踩"
    else:
        # 前一收盘必须在前一 MA5 上方，避免把从下方反抽称为回踩。
        touch = ((frame.close.shift(1) > short.shift(1)) &
                 (frame.low <= short) & (frame.high >= short))
        hits = frame.index[touch & (frame.index > i)]
        prior_volume = frame.vol.iloc[-6:-1].mean()
        ratio = last.vol / prior_volume if prior_volume > 0 and last.vol > 0 else None
        out.update({"上穿后触线次数": len(hits), "最近触线日": frame.trade_date.iloc[hits[-1]] if len(hits) else None,
                    "今日触线": bool(touch.iloc[-1]), "收盘站上MA5": bool(last.close > short.iloc[-1]),
                    "量/前5日均量": _num(ratio)})
        if last.close <= short.iloc[-1]:
            out["状态"] = "收盘未站回MA5"
        elif not touch.iloc[-1]:
            out["状态"] = "今日未从上方回踩触线"
        elif ratio is None:
            out["状态"] = "触线收回，量能未核实"
        else:
            out["状态"] = "缩量触线收回" if ratio < 1 else "触线收回，未缩量"
    return out


def _annual(cache, now, day, rows, window):
    if not _HISTORY_SLOT.acquire(blocking=False):
        return "历史读取繁忙，未核验上穿"
    try:
        days, versions = v3_series.calendar(cache, now)
        if days[-1] != day:
            return "历史与因子交易日不一致"
        a = Archive(cache, now, days[-(250 + window):])
        packed = v3_history._paired_suffix(a, list(rows))
        results = {}
        for code, data in packed.items():
            try:
                raw = pd.DataFrame(data[::-1])
                if (not data or raw.trade_date.tolist() != a.days[-len(raw):]
                        or abs(raw.close.iloc[-1] - rows[code]["收盘元"]) > 1e-4):
                    raise ValueError
                daily = bars._validated_daily(raw.drop(columns="adj_factor"))
                adj = raw[["trade_date", "adj_factor"]]
                if len(daily) < 250 + window:
                    daily, adj = v3_history.extend_stock(a, code, days, daily, adj)
                adjusted = bars._validated_daily(bars._qfq_or_error(daily, adj))
                results[code] = _cross(adjusted, window)
            except BAD:
                results[code] = {"状态": "日线或复权不完整"}
        a.check()
        v3_series.checked_calendar(versions)
        for code, value in results.items():
            rows[code]["年线核验"] = value
        return (f"最近{window}个交易日，日线前复权锚定{day}，昨日MA5≤MA250且今日严格上穿。"
                "上穿后另日从线上回踩，当日区间含当日收盘MA5才算触线，量比仅对前5日均量。"
                "均为收盘复核，触线收回不证明次日承接。")
    except BAD:
        return "日历、行情或复权分区未通过核验，不能判断上穿"
    finally:
        _HISTORY_SLOT.release()


def factor_snapshot(cache, now, day, fields):
    """Bounded, price-checked v45 view shared by chat and the morning brief."""
    a = Archive(cache, now, [day])
    path = cache / "factor_table" / f"{day}_v45.parquet"
    a.watch(path, day, 32 << 20)
    a.watch(cache / "tushare_daily" / f"{day}.parquet", day, 32 << 20)
    frame, meta = load_existing_factor_cache(cache, as_of_date=now.strftime("%Y%m%d"), required_day=day)
    if frame is None or not meta.get("daily_cross_checked"):
        raise ValueError("factor/daily evidence unavailable")
    with pq.ParquetFile(path) as pf:
        spec = pf.metadata
        if spec.num_row_groups > 64 or sum(spec.row_group(i).total_byte_size for i in range(spec.num_row_groups)) > 96 << 20:
            raise ValueError
        extra = sorted((set(fields) - set(frame)) & set(pf.schema_arrow.names))
        aux = pf.read(columns=["ts_code", *extra], use_threads=False).to_pandas()
    frame = frame.merge(aux, on="ts_code", validate="one_to_one")
    a.check()
    return frame, meta, a


def _compare(cache: Path, now: datetime, symbols: list[str], window: int) -> dict:
    _, day = cached_session(cache, now)
    if not day:
        return {"error": "缺少交易日历，无法确定最近收盘"}
    frame, meta, a = factor_snapshot(cache, now, day, _FIELDS)
    rows, unknown, duplicates = {}, [], []
    for symbol in symbols:
        s = symbol.strip().upper()
        if re.fullmatch(r"[0-9]{6}", s):
            hit = frame[frame.ts_code.str.split(".", regex=False).str[0] == s]
        elif re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", s):
            hit = frame[frame.ts_code == s]
        else:
            hit = frame[frame.name.str.upper() == s]
        if len(hit) != 1:
            unknown.append(s)
            continue
        r = hit.iloc[0]
        code = r.ts_code
        if code in rows:
            duplicates.append(s)
            continue
        rows[code] = {"代码": code, "名称": None if pd.isna(r["name"]) else r["name"],
                      "行业": None if pd.isna(r.industry) else r.industry,
                      **{label: _num(r.get(key)) for key, label in _FIELDS.items()}}
    evidence = _annual(cache, now, day, rows, window) if window and rows else None
    a.check()
    return {"交易日": day, "来源": "站内 v45 收盘因子与 TuShare 日线，非实时",
            "因子更新时间": meta["modified_at_shanghai"], "查询时间": now.isoformat(timespec="seconds"),
            "范围": "仅本批候选，按输入顺序，不代表全市场", "输入": len(symbols), "有效": len(rows),
            "未识别或歧义": unknown, "重复": duplicates, "年线口径或缺口": evidence,
            "口径": "v45 价量为原价口径，涨跌时超额为近20日分上证涨日、跌日分别求和的超额百分点。"
                    "缺值不作零，大单净额为估算，单日不能判断持续性。分开标明前复权与原价。",
            "明细": list(rows.values())}


def compare_setups(args, provider):
    from app.config import get_settings
    symbols, window = args.get("symbols"), args.get("cross_days", 0)
    if (not isinstance(symbols, list) or not 1 <= len(symbols) <= _LIMIT
            or not all(isinstance(s, str) and 1 <= len(s.strip()) <= 24 for s in symbols)
            or type(window) is not int or not 0 <= window <= 60):
        return {"error": "需明确提供1至20个名称或代码，年线核验窗口为0到60个交易日"}
    try:
        return _compare(get_settings().cache_dir, datetime.now(SHANGHAI), symbols, window)
    except BAD:
        return {"error": "最近收盘 v45 或日线未就绪、版本变动或数据不完整，不沿用旧日结论"}
