"""An opt-in close batch. No provider calls, model calls or cache generation here."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

from app.strategy.chat_research import factor_snapshot
from app.strategy.db import _POOL_COLS, _POOL_JSON
from mcp_server import v3_series
from mcp_server.v3_research import BAD, SHANGHAI, fixed_table, money

FLOW = ("prior4", "prior3", "prior2", "prior1", "today")
REQUIRED = ("roe", "comment_score", "consec_inflow")
COLUMNS = [c for c in _POOL_COLS if c not in {"reason", "run_date"}]


class Pending(Exception):
    """The caller must leave the previous report alone."""


def digest(payload):
    raw = json.dumps(payload, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def read_pool(cache, day, *, immutable=False):
    # Do not call init_db, select portfolio data, join future returns or fetch prose.
    db = cache / "strategy.db"
    if db.is_symlink() or not db.is_file():
        raise Pending("系统选股库不可用")
    if immutable and any(Path(str(db) + s).exists() and Path(str(db) + s).stat().st_size
                         for s in ("-wal", "-journal")):
        raise Pending("系统选股库正在更新")
    uri = db.resolve().as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")
    sql = f"SELECT {','.join(COLUMNS)} FROM stock_pool WHERE run_date=? ORDER BY focus_score DESC,ts_code"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as conn:
        rows = [dict(zip(COLUMNS, row)) for row in conn.execute(sql, (day,))]
    for row in rows:
        for field in _POOL_JSON:
            row[field] = json.loads(row[field])
    return rows


def _valid(n):
    try:
        return pd.notna(n) and math.isfinite(float(n))
    except (TypeError, ValueError):
        return False


def _breadth(frame, window):
    ma = frame[f"ma{window}"]
    valid = ma.gt(0) & frame.close.gt(0) & ma.lt(float("inf"))
    n = int(valid.sum())
    return {"n": n, "above": int((valid & frame.close.gt(ma)).sum())}


class ClosingPool:
    """Validate the scoring inputs, then bind the result to the persisted pool."""

    @classmethod
    def load(cls, cache, day, now=None):
        now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
        if day != now.strftime("%Y%m%d") or now.hour < 15:
            raise Pending("仅处理北京时间当日收盘")
        stage = "交易日历"
        try:
            days, versions = v3_series.calendar(cache, now)
            if len(days) < 6 or days[-1] != day:
                raise Pending("今日非有效收盘日")
            stage = "当日 v45 与收盘价"
            frame, meta, archive = factor_snapshot(cache, now, day, [*REQUIRED, "ma5", "youzi_relay_days"])
            stage = "评分因子与均线"
            frame = frame.set_index("ts_code")
            if not frame.index.is_unique or frame.index.hasnans:
                raise Pending("v45 含重复代码")
            if not set((*REQUIRED, "ma5", "ma20")).issubset(frame):
                raise Pending("v45 缺少评分因子或均线列")
            for col in REQUIRED:
                if not frame[col].notna().any():
                    raise Pending(f"v45 整列缺失 {col}")
            stage = "每日指标"
            basic = fixed_table(archive, "tushare_daily_basic", day, ["circ_mv", "turnover_rate"], 4000)
            frame = frame.join(basic.set_index("ts_code")[["circ_mv", "turnover_rate"]].add_prefix("basic_"))
            stage = "连续五日大单"
            flows = pd.concat([money(archive, d) for d in days[-5:]], axis=1)
            frame = frame.join(flows.set_axis(list(FLOW), axis=1))
            stage = "日线量价"
            # Prior MA5 is a pre-existing reference. Never use today's MA as a prior level.
            bars = [fixed_table(archive, "tushare_daily", d,
                                ["close", "vol", "low", "high", "pre_close"], 4000)
                    .set_index("ts_code") for d in days[-6:]]
            obj = cls()
            obj.bars = bars
            obj.cache, obj.day, obj.frame = cache, day, frame
            obj.archive, obj.versions = archive, versions
            obj.path = cache / "closing_pool" / f"{day}.json"
            obj.stats = {"version": 1, "day": day, "factor_time": meta["modified_at_shanghai"],
                         "sample": len(frame), "days": list(days[-5:])}
            for n in (5, 20):
                obj.stats[f"ma{n}"] = _breadth(frame, n)
                if not obj.stats[f"ma{n}"]["n"]:
                    raise Pending(f"MA{n} 没有有效样本")
            from app.strategy.market_sentiment import _CAP_MICRO, _CAP_LARGE
            cap = frame.basic_circ_mv / 10000
            obj.stats["size"] = {
                "微盘": _breadth(frame[cap.gt(0) & cap.lt(_CAP_MICRO)], 5),
                "中盘": _breadth(frame[cap.between(_CAP_MICRO, _CAP_LARGE)], 5),
                "大盘": _breadth(frame[cap.gt(_CAP_LARGE) & cap.lt(float("inf"))], 5),
            }
            obj.stats["bounds"] = [_CAP_MICRO, _CAP_LARGE]
            obj.check()
            obj.stats["inputs"] = digest(sorted((str(p.relative_to(cache)), v)
                                                for p, v in archive.versions.items()))
            return obj
        except BAD as exc:
            raise Pending(f"{stage}未通过同日完整性校验") from exc

    def check(self):
        try:
            self.archive.check()
            v3_series.checked_calendar(self.versions)
        except BAD as exc:
            raise Pending("读取期间收盘文件已变化") from exc

    def check_signals(self, signals):
        # A provider can return an empty money table even when the files are
        # present. Check before matching to avoid a false zero-result batch.
        if signals.empty or not signals.index.is_unique:
            raise Pending("信号缺失或重复")
        matched = self.frame.reindex(signals.index)
        complete = matched[list(FLOW)].notna().all(axis=1) & matched.close.notna()
        if not complete.any():
            raise Pending("信号无法与收盘档对齐")
        for field, expected, tolerance in (
            ("close", matched.close, .0001),
            ("main_flow_1d", matched.today, .005001),
            ("main_flow_3d", matched.prior2 + matched.prior1 + matched.today, .005001),
        ):
            observed = pd.to_numeric(signals.loc[complete, field], errors="coerce")
            if observed.isna().any() or (observed - expected[complete]).abs().gt(tolerance).any():
                raise Pending("策略信号与收盘档不一致")

    def enrich(self, rows):
        """Per-name exclusions occur before sector caps and score percentiles."""
        from app.strategy.screener import _inflow_counts
        ready = []
        for row in rows:
            code = row["ts_code"]
            if code not in self.frame.index:
                continue
            f = self.frame.loc[code]
            fields = (*REQUIRED, "close", "basic_circ_mv", "basic_turnover_rate",
                      *FLOW)
            if not all(_valid(f[k]) for k in fields):
                continue
            if f.close <= 0 or f.basic_circ_mv <= 0 or f.basic_turnover_rate < 0:
                continue
            if not float(f.consec_inflow).is_integer() or f.consec_inflow < 0:
                continue
            # The original score caps this contribution at five sessions.
            if _inflow_counts([f[k] for k in FLOW])[1] != min(5, f.consec_inflow):
                raise Pending("连续净流入天数与五日资金方向不符")
            if any(not _valid(row[k]) or abs(row[k] - v) > tol for k, v, tol in (
                ("close", f.close, .0001), ("main_flow_1d", f.today, .005001),
                ("main_flow_3d", f.prior2 + f.prior1 + f.today, .005001),
            )):
                raise Pending("信号与同日收盘价或近三日资金不一致")
            row.update(roe=float(f.roe), comment_score=float(f.comment_score),
                       consec_inflow=int(f.consec_inflow))
            if _valid(f.get("youzi_relay_days")):
                row["youzi_relay_days"] = int(f.youzi_relay_days)
            ready.append(row)
        if rows and not ready:
            raise Pending("初筛匹配项均缺少完整评分证据")
        self.stats.update(matched=len(rows), excluded=len(rows)-len(ready))
        return ready

    def store(self, expected):
        # Only the pool producer calls this after the regular database commit.
        rows = read_pool(self.cache, self.day)
        want = sorted(expected, key=lambda r: (-r["focus_score"], r["ts_code"]))
        if len(rows) != len(want) or any(
            actual[k] != original.get(k) for actual, original in zip(rows, want) for k in COLUMNS
        ):
            raise Pending("入库结果不一致，保留原报告")
        self.check()
        receipt = {**self.stats, "rows": len(rows), "pool": digest(rows),
                   "built": datetime.now(SHANGHAI).isoformat(timespec="seconds")}
        if self.path.parent.is_symlink():
            raise Pending("批次记录目录异常")
        self.path.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False) as tmp:
            try:
                json.dump(receipt, tmp, allow_nan=False)
                tmp.flush()
                os.fsync(tmp.fileno())
                os.replace(tmp.name, self.path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)

    def verified(self, batch=None):
        try:
            if self.path.parent.is_symlink() or self.path.is_symlink() or self.path.stat().st_size > 8192:
                raise Pending("批次凭据异常")
            meta = json.loads(self.path.read_text())
            if not isinstance(meta, dict) or any(meta.get(k) != v for k, v in self.stats.items()):
                raise Pending("当日因子或资金版本已变化")
            rows = read_pool(self.cache, self.day)
            self.check()
            counts = [meta[k] for k in ("signals", "matched", "excluded", "qualified", "rows")]
            if not all(type(v) is int and v >= 0 for v in counts):
                raise Pending("选股批次统计字段无效")
            from app.strategy.stock_pool import _POOL_MAX
            signals, matched, excluded, qualified, stored = counts
            if (not signals or not signals >= matched >= matched - excluded >= qualified
                    or (matched and matched == excluded) or stored != min(qualified, _POOL_MAX)
                    or stored != len(rows)
                    or digest(rows) != meta["pool"] or not meta["label"] or not meta["built"]
                    or (batch is not None and digest(meta) != batch)):
                raise Pending("选股池与本批记录不一致")
            return rows, meta
        except BAD + (sqlite3.Error,) as exc:
            raise Pending("尚无可核验的收盘选股批次") from exc

    def select(self, pool, meta, state, can_open, limit):
        eligible = [r for r in pool if r["is_focus"]] if can_open else pool
        picks = eligible[:limit]
        state.update(meta=meta, eligible=len(eligible), focus=sum(bool(r["is_focus"]) for r in pool),
                     review_count=len(picks), evidence={})
        for r in picks:
            code = r["ts_code"]
            f = self.frame.loc[code]
            state["evidence"][code] = {
                "rank": 1 + sum(p["focus_score"] > r["focus_score"] for p in pool),
                "score": r["focus_score"], "penalty": r["risk_penalty"],
                "strategy": r["strategy_label"], "nets": [float(f[k]) for k in FLOW],
                "ma20": float(f.ma20) if _valid(f.ma20) and f.ma20 > 0 else None,
                "test": prior_test(self.bars, code),
            }
        return picks


def prior_test(bars, code):
    """Unadjusted daily evidence only. Exclude gaps in comparable prices."""
    if len(bars) != 6 or any(code not in b.index for b in bars):
        return None
    rows = [b.loc[code] for b in bars]
    if any(not _valid(r[k]) or r[k] <= 0 for r in rows for k in ("close", "vol")):
        return None
    if any(not _valid(b.pre_close) or abs(a.close-b.pre_close) > .0001
           for a, b in zip(rows, rows[1:])):
        return None
    today = rows[-1]
    if not _valid(today.low) or not _valid(today.high) or not 0 < today.low <= today.close <= today.high:
        return None
    level = sum(float(r.close) for r in rows[:-1]) / 5
    volume = float(today.vol) * 5 / sum(float(r.vol) for r in rows[:-1])
    if rows[-2].close <= level:
        label = "前收未在前日均线上方，不判回踩"
    elif today.close < level:
        label = "收盘失守"
    elif today.low > level:
        label = "未触及"
    elif today.close == level:
        label = "触线，未收回上方"
    else:
        label = "缩量触线收回" if volume < 1 else "触线收回，未缩量"
    return {"level": level, "low": float(today.low), "volume": volume, "label": label}
