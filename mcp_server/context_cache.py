"""Fixed cost, closed partitions only. Never call a provider or a cache builder."""
from datetime import datetime
import math
import re
import time

import pandas as pd
import pyarrow.parquet as pq

from mcp_server import context_contract as contract
from mcp_server.closed_research import _require, _version
from mcp_server.p0_preview import SHANGHAI
from mcp_server.stock_study import _calendar


class _Files:
    def __init__(self, cache, now):
        self.cache = cache
        self.now = now
        self.seen = {}
        self.stamps = []
        self.start = time.monotonic()

    def read(self, name, day, fields, *, lower=1, upper=10000, series=False):
        _require(time.monotonic() - self.start < 3.5 and len(self.seen) < 14)
        factors = name == "factor_table"
        path = self.cache / name / (day + ("_v45" if factors else "") + ".parquet")
        size = (32 if factors else 4) << 20
        version = _version(path, size)
        stamp = datetime.fromtimestamp(version[3] / 1e9, SHANGHAI)
        _require(day + "150000" <= stamp.strftime("%Y%m%d%H%M%S") and stamp <= self.now)
        with pq.ParquetFile(path) as pf:
            cols = ["ts_code", *([] if factors else ["trade_date"]), *fields.split()]
            _require(lower <= pf.metadata.num_rows <= upper and pf.num_row_groups <= 64
                     and sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups))
                     <= (96 if factors else 16) << 20)
            table = pf.read(columns=cols, use_threads=False)
            _require(table.column_names == cols)
            df = table.to_pandas(use_threads=False)
        _require(len(df) == table.num_rows and df.ts_code.notna().all())
        if not factors and not series:
            _require(df.trade_date.eq(day).all() and df.trade_date.notna().all())
        _require(_version(path, size) == version and self.seen.get(path, version) == version)
        self.seen[path] = version
        self.stamps.append(stamp)
        return df


def _indices(files, dates):
    from app.strategy.index_board import INDICES

    days = dates[-21:]
    _require(len(days) == 21)
    series = {}
    for code, label in contract.BENCHMARKS.items():
        _require((code, label) in INDICES)
        offset = len(files.stamps)
        try:
            df = files.read("tushare_index_" + code, days[-1], "close pre_close pct_chg",
                            lower=21, upper=100, series=True)
            _require(df.ts_code.eq(code).all() and df.trade_date.is_unique
                     and df.trade_date.notna().all())
            df = df.sort_values("trade_date").tail(21)
            _require(df.trade_date.tolist() == days)
            closes = df.close.tolist()
            _require(all(math.isfinite(x) and x > 0 for x in closes))
            for prev, close, ref, pct in zip(closes, closes[1:], df.pre_close[1:], df.pct_chg[1:]):
                _require(abs(ref-prev) <= .011 and abs((close/prev-1)*100-pct) <= .02)
            series[code] = dict(close=closes[-1], ma20=round(math.fsum(closes[1:])/20, 4),
                                **{"pct"+str(n): round(100*(closes[-1]/closes[-1-n]-1), 4)
                                   for n in (1, 5, 20)})
        except (ValueError, TypeError, OSError, ArithmeticError):
            del files.stamps[offset:]
    _require(series)
    return dict(days=days, series=series)


def _themes(files, dates):
    from app.factors.theme_wide import _is_junk_concept
    from app.strategy.sector_attribution import _compound_pct

    days = dates[-5:]
    _require(len(days) == 5)
    history = []
    for d in days:
        df = files.read("ths_concept_flow", d, "name company_num net_amount pct_change", lower=50)
        _require(df.ts_code.is_unique and df.name.is_unique and
                 df.ts_code.str.fullmatch(r"[0-9]{6}\.TI").all() and df.name.notna().all())
        history.append({(r.ts_code, r.name): r for r in df.itertuples()
                        if isinstance(r.name, str) and not _is_junk_concept(r.name)
                        and re.fullmatch(r"[\w ·.+&（）()/-]{1,40}", r.name)
                        and all(pd.notna(x) and math.isfinite(x)
                                for x in (r.company_num, r.net_amount, r.pct_change))
                        and 5 <= r.company_num <= 10000 and r.company_num == int(r.company_num)
                        and -100 < r.pct_change < 100})
    common = set.intersection(*(set(m) for m in history))
    _require(len(common) >= max(50, .9 * max(map(len, history))))
    def ranking(m):
        return sorted(common, key=lambda k: (-m[k].net_amount, k))
    prior = {k: i for i, k in enumerate(ranking(history[-2]), 1)}
    today = history[-1]
    leaders = []
    for k in ranking(today)[:5]:
        group = [m[k] for m in history]
        leaders.append(dict(theme=k[1], prior_rank=prior[k], companies=int(today[k].company_num),
                            net_yi=round(today[k].net_amount, 4), pct1=round(today[k].pct_change, 4),
                            net5_yi=round(math.fsum(r.net_amount for r in group), 4),
                            positive_days=sum(r.net_amount > 0 for r in group),
                            pct5=_compound_pct([r.pct_change for r in group])))
    up = {k for k in common if today[k].pct_change > 0}
    inflow = {k for k in common if today[k].net_amount > 0}
    return dict(days=days, total=len(df), matched=len(common), up=len(up), inflow=len(inflow),
                up_and_inflow=len(up & inflow), leaders=leaders)


def verify_equities(cache, codes, day, now, seen):
    """Only permit a 302 code when the same day's listed-equity record confirms it."""
    from app.strategy.realtime_hub import _is_a_stock
    _require(all(isinstance(c, str) and re.fullmatch(r"[0-9]{6}\.(?:SH|SZ|BJ)", c) for c in codes))
    extra = {c for c in codes if not _is_a_stock(c)}
    if not extra:
        return
    _require(all(re.fullmatch(r"302[0-9]{3}\.SZ", c) for c in extra))
    path = cache / "tushare_stock_basic" / (day + ".parquet")
    _require(path.is_file() and not path.is_symlink())
    version = _version(path, 4 << 20)
    stamp = datetime.fromtimestamp(version[3]/1e9, SHANGHAI)
    _require(stamp <= now and stamp.strftime("%Y%m%d") == day)
    with pq.ParquetFile(path) as pf:
        _require(4000 <= pf.metadata.num_rows <= 10000 and pf.num_row_groups <= 64 and
                 sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) <= 16 << 20)
        table = pf.read(columns=["ts_code","symbol","market","list_date"], use_threads=False)
    records = [r for r in table.to_pylist() if r["ts_code"] in extra]
    _require(len(records) == len(extra) and {r["ts_code"] for r in records} == extra)
    for r in records:
        _require(r["ts_code"] == r["symbol"] + ".SZ" and r["market"] == "创业板"
                 and re.fullmatch(r"[0-9]{8}", r["list_date"]) and r["list_date"] <= day)
        datetime.strptime(r["list_date"], "%Y%m%d")
    _require(_version(path, 4 << 20) == version == seen.get(path, version))
    seen[path] = version


def _equities(files, day, df):
    _require(df.ts_code.is_unique)
    verify_equities(files.cache, df.ts_code, day, files.now, files.seen)
    return df.set_index("ts_code").sort_index()


def _valuation(files, dates):
    d = dates[-1]
    basic = _equities(files, d, files.read("tushare_daily_basic", d, "close pe_ttm pb", lower=4000))
    daily = _equities(files, d, files.read("tushare_daily", d, "close", lower=4000))
    _require(basic.index.equals(daily.index) and basic.close.notna().all() and daily.close.notna().all()
             and all(math.isfinite(x) and x > 0 for x in basic.close)
             and (basic.close - daily.close).abs().le(.001).all())
    def positive(col):
        return [v for v in col if pd.notna(v) and math.isfinite(v) and v > 0]
    pe, pb = positive(basic.pe_ttm), positive(basic.pb)
    _require(min(len(pe), len(pb)) >= len(basic) * .5)
    from statistics import median
    return dict(total=len(basic), pe_n=len(pe), pb_n=len(pb), below_book=sum(v < 1 for v in pb),
                median_pe_ttm=round(median(pe), 4), median_pb=round(median(pb), 4))


def _seats(files, dates):
    from app.strategy.lhb_inst import _agg_inst, _INST_SEAT
    from app.strategy.realtime_hub import _is_a_stock

    df = files.read("tushare_lhb_inst", dates[-1], "exalter net_buy buy sell reason")
    df = df.loc[df.exalter.eq(_INST_SEAT)]
    keep = []
    for code, rows in df.groupby("ts_code"):
        if (_is_a_stock(code) and re.fullmatch(r"[0-9]{6}\.(?:SH|SZ|BJ)", code)
                and rows.reason.notna().all() and rows.reason.nunique() == 1
                and all(isinstance(r, str) and r.strip() for r in rows.reason)
                and not rows.duplicated(["net_buy"]).any()
                and all(pd.notna(v) and math.isfinite(v) for v in rows.net_buy)):
            keep.append(code)
    totals = _agg_inst(df[df.ts_code.isin(keep)])
    _require(keep and set(keep) == set(totals))
    net = [round(t["net"] * 1e8, 2) for t in totals.values()]
    _require(all(math.isfinite(v) for v in net))
    return dict(with_seats=int(df.ts_code.nunique()), excluded=int(df.ts_code.nunique())-len(keep),
                positive=sum(v > 0 for v in net), negative=sum(v < 0 for v in net), flat=net.count(0))


def _quality(files, dates):
    from app.strategy import screener
    from mcp_server.factor_screen_preview import load_existing_factor_cache

    day = dates[-1]
    _require(screener._FACTOR_TABLE_VERSION == "v45")
    df = files.read("factor_table", day,
                    "holder_asof holder_days_old holder_chg_pct dtnp_yoy_pos", lower=4000)
    files.read("tushare_daily", day, "close", lower=4000)
    core, meta = load_existing_factor_cache(files.cache, as_of_date=files.now.strftime("%Y%m%d"),
                                            required_day=day)
    _require(core is not None and meta["daily_cross_checked"] and df.ts_code.equals(core.ts_code))
    _equities(files, day, df)
    end = pd.to_datetime(df.holder_asof, format="%Y%m%d", errors="coerce")
    age = (pd.Timestamp(day) - end).dt.days
    def finite(s):
        return s.notna() & s.abs().lt(math.inf)
    def condition(key, expected):
        f = screener._FACTOR_INDEX[key]
        _require((f["col"], f["op"], f["val"]) == expected)
        return screener._apply_condition(df, f).fillna(False)
    valid = (age.ge(0) & age.eq(df.holder_days_old) & finite(df.holder_chg_pct)
             & df.holder_chg_pct.gt(-100))
    recent = valid & condition("holder_fresh", ("holder_days_old", "le", 45))
    shrink = recent & condition("holder_down", ("holder_chg_pct", "le", -3))
    eligible = finite(df.dtnp_yoy_pos)
    growth = eligible & condition("bull_dtnp_yoy20", ("dtnp_yoy_pos", "ge", 20))
    return dict(total=len(df), holder_valid=int(valid.sum()), recent=int(recent.sum()),
                shrinking=int(shrink.sum()), growth_valid=int(eligible.sum()), growing=int(growth.sum()),
                comparable=int((recent & eligible).sum()), both=int((shrink & growth).sum()))


_READERS = dict(indices=_indices, themes=_themes, valuation=_valuation, seats=_seats, quality=_quality)


def read(cache, day, now, parts):
    files = _Files(cache, now)
    dates, calendar = _calendar(cache, day)
    data, stamps = {}, []
    for p in parts:
        offset = len(files.stamps)
        try:
            row = _READERS[p](files, dates)
            contract._project(p, row, day)
            stamp = max(files.stamps[offset:])
            data[p] = dict(row, available=True, partition_at=stamp.isoformat())
            stamps.append(stamp)
        except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, ImportError):
            data[p] = dict(available=False)
    _require(stamps and all(_version(path, 32 << 20) == version
                            for path, version in {**calendar, **files.seen}.items()))
    return data, max(stamps).isoformat()
