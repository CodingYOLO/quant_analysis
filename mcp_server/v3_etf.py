"""Website-only ETF evidence. Basket, specific fund and index are separate populations."""
from contextlib import closing
from datetime import datetime
import math
import sqlite3

from mcp_server.batch_output import ETF_CODES, _number
from mcp_server.closed_research import _require, _version
from mcp_server.context_cache import _Files
from mcp_server.v3_series import calendar, checked_calendar, SHANGHAI

BENCHMARK = {"510300.SH":"399300.SZ", "159915.SZ":"399006.SZ", "588000.SH":"000688.SH"}
# The site's index board archives CSI 300 under the Shanghai identifier.
# Do not stitch it to the Shenzhen series or infer fund NAV from it.
BOARD_REFERENCE = {**BENCHMARK,"510300.SH":"000300.SH"}


def index_series(cache, index, now, *, historical_end=None, limit=60):
    """Choose one complete website index range. Fail closed on gaps and replacements."""
    import pyarrow.parquet as pq
    from app.strategy.index_board import INDICES
    from mcp_server.v3_series import daily, period_series, alignment, _next_open, build_key_levels
    _require(index in dict(INDICES) and type(limit) is int and 1<=limit<=120)
    dates, versions = calendar(cache,now,historical_end)
    end = dates[-1]
    following = _next_open(cache, end, versions)
    folder = cache/"tushare_index_range"
    _require(not folder.is_symlink() and len(dates)>=60)
    candidates = []
    for i,path in enumerate(folder.iterdir()):
        _require(i<4096)
        if not path.name.startswith(index+"_") or not path.name.endswith("_"+end+".parquet"):
            continue
        start = path.stem.split("_")[1]
        if (path.name==f"{index}_{start}_{end}.parquet" and len(start)==8 and
                start.isascii() and start.isdigit() and start<=dates[-60]):
            candidates.append(path)
    _require(candidates)
    path = min(candidates)
    stamp = _version(path,4<<20)
    at = datetime.fromtimestamp(stamp[3]/1e9,SHANGHAI)
    _require(at<=now and at.strftime("%Y%m%d%H%M%S")>=end+"150000")
    with pq.ParquetFile(path) as pf:
        _require(60<=pf.metadata.num_rows<=5000 and pf.num_row_groups<=64 and sum(
            pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups))<=16<<20)
        raw=pf.read(columns=["trade_date","ts_code","open","high","low","close","pre_close","vol"],
                    use_threads=False).to_pandas()
    _require(raw.ts_code.notna().all() and raw.ts_code.eq(index).all())
    frame=daily._validated_daily(raw)
    _require(frame.trade_date.iloc[-1]==end)
    expected=[d for d in dates if d>=path.stem.split("_")[1]]
    frame=frame.tail(len(expected)).reset_index(drop=True)
    _require(frame.trade_date.tolist()==expected and len(frame)>=60
             and (frame.close.shift()-frame.pre_close).iloc[1:].abs().le(.011).fillna(False).all())
    periods=period_series(frame,following,limit)
    levels=build_key_levels(frame)
    _require(_version(path,4<<20)==stamp)
    checked_calendar(versions)
    return dict(source="TuShare index_daily / index_board",symbol=index,name=dict(INDICES)[index],
                data_kind="REAL_LOCAL_CACHE",trade_date=end,first_day=expected[0],sessions=len(frame),
                live=False,historical=historical_end is not None,checked_at=now.isoformat(),updated_at=at.isoformat(),
                coverage=1,price_unit="点",adjustment="指数原值",periods=periods,levels=levels,
                alignment=alignment(periods),returns_pct={str(n):round(
                    100*(frame.close.iloc[-1]/frame.close.iloc[-n-1]-1),4) for n in (1,5,20)})


def compare_references(cache, codes, now, *, historical_end=None, limit=30):
    """Rank co-dated benchmark prices only. A missing ETF never inherits index data."""
    _require(type(codes) is list and 1<=len(codes)<=len(ETF_CODES)
             and set(codes)<=ETF_CODES and len(set(codes))==len(codes))
    dates, versions=calendar(cache,now,historical_end)
    parts={}
    for code in codes:
        try:
            data=index_series(cache,BOARD_REFERENCE[code],now,historical_end=historical_end,limit=limit)
            _require(data["trade_date"]==dates[-1])
            parts[code]=data
        except (OSError,KeyError,ValueError,TypeError,ArithmeticError):
            continue
    checked_calendar(versions)
    _require(calendar(cache,now,historical_end)[0]==dates)
    ordered=sorted(parts.values(),key=lambda v:(-v["returns_pct"]["20"],v["symbol"]))
    return dict(source="网站指数区间缓存",trade_date=dates[-1],checked_at=now.isoformat(),
                data_kind="REAL_LOCAL_CACHE",historical=historical_end is not None,live=False,
                references=parts,missing_indices=[BOARD_REFERENCE[c] for c in codes if c not in parts],
                order_20d=[v["symbol"] for v in ordered] if len(ordered)>=2 else [],
                missing_fund_fields=["price","shares","nav","weights"],
                note="只比较同日跟踪指数价格表现，不能据此判定ETF价格、申赎、成分贡献或跟踪误差。")


def _db_version(db):
    # Never create a sidecar or ignore a live writer's journal.
    for suffix in ("-wal","-shm","-journal"):
        side = db.with_name(db.name + suffix)
        _require(not side.exists() and not side.is_symlink())
    return _version(db, 256<<20)


def _basket(db, dates, now):
    stamp = _db_version(db)
    _require(2<=len(dates)<=21 and dates==sorted(set(dates)))
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro&immutable=1",
                                 uri=True,timeout=.1)) as con:
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        _require(con.execute("SELECT freq,unit,lag_days,enabled FROM metric_meta "
                             "WHERE code='etf_share_chg'").fetchall()==[("daily","亿份",1,1)])
        rows = con.execute("SELECT trade_date,as_of,source,is_stale,value,ingested_at "
                           "FROM macro_daily WHERE code='etf_share_chg' AND trade_date BETWEEN ? AND ? "
                           "ORDER BY trade_date LIMIT 21",(dates[1],dates[-1])).fetchall()
    _require(stamp==_db_version(db) and len(rows)==len(set(r[0] for r in rows))
             and all(r[0] in dates[1:] for r in rows))
    by_date = {r[0]:r for r in rows}
    history = []
    for prev, d in zip(dates, dates[1:]):
        item = dict(label_day=d, expected_as_of=prev, delta_yi=None, gap="missing")
        if d in by_date:
            _,as_of,source,stale,value,at = by_date[d]
            try:
                written = datetime.strptime(at,"%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI)
                _require(written<=now and written.strftime("%Y%m%d")>=prev and as_of==prev
                         and source=="tushare:fund_share" and stale==0 and _number(value))
                item.update(delta_yi=value, ingested_at=written.isoformat(), gap=None)
            except (TypeError,ValueError):
                item["gap"]="stale" if stale else "unverified"
        history.append(item)
    values = [v["delta_yi"] for v in history if not v["gap"]]
    return dict(scope="宽基ETF篮子", source="TuShare fund_share / macro_daily", unit="亿份",
                history=history, coverage=len(values)/len(history), available=not history[-1]["gap"],
                sum_yi=math.fsum(values) if len(values)==len(history) else None,
                note="按上一交易日份额变化，缺日断开。不代表单只ETF、净申购金额或当日资金。")


def _benchmark(files, code, dates):
    days = dates[-21:]
    _require(len(days)==21)
    index = BENCHMARK[code]
    df = files.read("tushare_index_"+index,days[-1],"close pre_close pct_chg",
                    lower=21,upper=100,series=True)
    _require(df.ts_code.eq(index).all() and df.trade_date.is_unique)
    df = df.sort_values("trade_date").tail(21)
    _require(df.trade_date.tolist()==days)
    prices = df.close.tolist()
    _require(all(math.isfinite(n) and n>0 for n in prices))
    for prev,px,ref,pct in zip(prices, prices[1:], df.pre_close.iloc[1:], df.pct_chg.iloc[1:]):
        _require(abs(prev-ref)<=.011 and abs(100*(px/prev-1)-pct)<=.02)
    return dict(available=True, code=index, source="TuShare index_daily",unit="%",
                starts={str(n):days[-n-1] for n in (1,5,20)}, end=days[-1],
                returns={str(n):round(100*(prices[-1]/prices[-n-1]-1),4) for n in (1,5,20)},
                updated_at=files.stamps[-1].isoformat())


def etf_study(cache, code, now, *, historical_end=None):
    _require(code in ETF_CODES)
    dates, versions = calendar(cache,now,historical_end)
    files = _Files(cache,now)
    parts = {}
    missing = ["fund_shares","fund_nav","fund_daily","constituent_weights"]
    for name, fetch in (("basket",lambda:_basket(cache/"macro.db",dates[-6:],now)),
                        ("benchmark",lambda:_benchmark(files,code,dates))):
        try:
            parts[name] = fetch()
        except (ValueError,TypeError,KeyError,sqlite3.Error,OSError,ArithmeticError):
            parts[name] = dict(available=False,reason="缺分区、日期未对齐或快照不可安全读取")
        if not parts[name]["available"]:
            missing.append(name)
    _require(all(_version(p,4<<20)==v for p,v in files.seen.items()))
    checked_calendar(versions)
    return dict(data_kind="REAL_LOCAL_CACHE",symbol=code, trade_date=dates[-1],live=False,
                historical=historical_end is not None,checked_at=now.isoformat(),
                parts=parts, missing=missing, note="指数价格回报只作参照，不可当作ETF回报或跟踪误差。")


def fund_linkage(code, dates, shares, etf_pct, index_pct, weights, changes, *, effective, index):
    """Offline, explicitly point-in-time inputs only. No substitution for missing ETF data."""
    from app.macro.adapters.ts_flow import etf_share_delta
    _require(code in ETF_CODES and index==BENCHMARK[code] and 2<=len(dates)<=21
             and dates==sorted(set(dates)) and effective==dates[-1]
             and all(datetime.strptime(d,"%Y%m%d").strftime("%Y%m%d")==d for d in dates)
             and shares.attrs.get("data_kind") in ("MOCK","REAL_LOCAL_CACHE")
             and shares.attrs.get("unit")=="万份" and shares.ts_code.eq(code).all()
             and shares.trade_date.tolist()==dates and shares.columns.is_unique
             and all(_number(v) and v>0 for v in shares.fd_share.tolist())
             and _number(etf_pct) and _number(index_pct) and -100<etf_pct<100 and -100<index_pct<100
             and 0<len(weights)<=1000 and changes.keys()<=weights.keys()
             and all(_number(w) and 0<w<=1 for w in weights.values())
             and abs(math.fsum(weights.values())-1)<1e-6
             and all(_number(v) and -100<v<100 for v in changes.values()))
    delta = etf_share_delta(shares).iloc[1:].tolist()
    covered = math.fsum(weights[k] for k in changes)
    return dict(data_kind=shares.attrs["data_kind"], symbol=code, benchmark=index, trade_date=effective,
                share_days=dates[1:], share_change_yi=delta, price_minus_index_pp=round(etf_pct-index_pct,4),
                covered_weight=covered, members=len(weights), priced=len(changes),
                observed_contribution_pp=math.fsum(v*weights[k] for k,v in changes.items()) if changes else None,
                note="份额差为亿份。权重只计有效样本，不重标权重。价格相对指数为单期百分点差，不能代替净值跟踪误差。")
