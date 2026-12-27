"""Website-only ETF evidence. Basket, specific fund and index are separate populations."""
from datetime import datetime
import math
import sqlite3

from mcp_server.batch_output import ETF_CODES, _number
from mcp_server.closed_research import _require, _version
from mcp_server.context_cache import _Files
from mcp_server.v3_research_contract import REFERENCES as BOARD_REFERENCE
from mcp_server.v3_series import index_frame, calendar, checked_calendar
from mcp_server.v3_history import _basket

# The site's index board archives CSI 300 under the Shanghai identifier.
# Do not stitch it to the Shenzhen series or infer fund NAV from it.
BENCHMARK = {**BOARD_REFERENCE, "510300.SH":"399300.SZ"}


def index_series(cache, index, now, *, historical_end=None, limit=60):
    """Choose one complete website index range. Fail closed on gaps and replacements."""
    from app.strategy.index_board import INDICES
    from mcp_server.v3_series import period_series, alignment, _next_open, build_key_levels
    _require(index in dict(INDICES) and type(limit) is int and 1<=limit<=120)
    dates, versions = calendar(cache,now,historical_end)
    end = dates[-1]
    following = _next_open(cache, end, versions)
    frame,path,stamp,at,expected = index_frame(cache,index,now,dates)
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
