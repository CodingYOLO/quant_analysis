"""Continuous observations only. Keep concepts, paired L1 estimates and orders apart."""
from datetime import datetime
import math

from mcp_server.closed_research import _require, _version
from mcp_server.context_cache import _Files, _themes
from mcp_server.research_evidence import intraday_rotation
from mcp_server.stock_study import _Partitions
from mcp_server.v3_series import calendar, checked_calendar, symbols_for, SHANGHAI


def sample_l1(snapshot, industry, at, *, trade_day, data_kind):
    """Consumer of one existing atomic read. No feed, polling, storage or mapping refresh."""
    from app.strategy.realtime_hub import _is_a_stock
    from app.strategy.realtime_fund import active_net_yi
    from mcp_server.freshness import tick_evidence, session_evidence
    phase=session_evidence(at,trade_day)["clock_phase"]
    _require(trade_day is True and phase in ("continuous_am","continuous_pm")
             and data_kind in ("MOCK","REAL_LOCAL_CACHE"))
    rows, external=snapshot.read_l1()
    _require(len(rows)<=30000)
    values={}
    for code,q in rows.items():
        group=industry.get(code)
        if (not group or not _is_a_stock(code) or code in external or q.get("ts_code")!=code
                or not tick_evidence(at,q,kind="active_flow")["usable"] or at.timestamp()-q["ts"]>75):
            continue
        stamp=datetime.fromtimestamp(q["ts"],SHANGHAI)
        if session_evidence(stamp,trade_day)["clock_phase"]!=phase:
            continue
        values[code]=(group,stamp,active_net_yi(q["inner"],q["outer"],q["price"]),
                      q["price"],q["prev_close"],q["inner"],q["outer"])
    return dict(data_kind=data_kind,at=at,values=values,source="snapshot.read_l1")


def rotation_window(samples, now, *, trade_day):
    """Intersect before summation. Drop a symbol for the whole window if any frame is unsafe."""
    from collections import defaultdict
    from mcp_server.batch_output import _name
    _require(4<=len(samples)<=64 and all(s["source"]=="snapshot.read_l1"
             and s["data_kind"]==samples[0]["data_kind"] and len(s["values"])<=10000 for s in samples))
    common=set.intersection(*(set(s["values"]) for s in samples))
    groups=defaultdict(list)
    for code in sorted(common):
        series=[s["values"][code] for s in samples]
        if (len({(r[0],r[4]) for r in series})==1 and series[-1][1]>series[0][1] and
                all(a[1]<=b[1] and a[5]<=b[5] and a[6]<=b[6] and (a[1]!=b[1] or a==b)
                    for a,b in zip(series,series[1:]))):
            groups[_name(series[0][0])].append(code)
    groups={k:v for k,v in groups.items() if len(v)>=3}
    _require(len(groups)>=2)
    frames=[]
    for s in samples:
        value=s["values"]
        frames.append(dict(data_kind=s["data_kind"],source="L1_paired",sample_at=s["at"],
            pair_version="verified_common_intersection",oldest_flow_at=min(
                value[c][1] for members in groups.values() for c in members),
            net_yi={k:round(math.fsum(value[c][2] for c in members),4) for k,members in groups.items()}))
    result=continuous(frames,now,trade_day=trade_day)
    total=len(set.union(*(set(s["values"]) for s in samples)))
    result.update(eligible_union=total,paired=sum(map(len,groups.values())),
                  coverage_basis="各帧最近75秒有效且有行业映射的股票并集。全窗口交集并剔除回退、计数重置和不足三股的组。")
    for r in result["most_improved"]+result["most_reduced"]:
        codes=groups[r["industry"]]
        start=samples[0]["values"]
        changes=[[100*(s["values"][c][3]/start[c][3]-1) for c in codes] for s in samples]
        price=[round(math.fsum(v)/len(v),4) for v in changes]
        r.update(paired=len(codes),equal_return_pct=price,up_in_window=sum(x>0 for x in changes[-1]),
                 opposite_price_flow=price[-1]*r["change_net_yi"]<0)
    return result


def trajectory(values):
    """Path starts at zero immediately before the window. No earlier cost basis."""
    _require(2<=len(values)<=64 and all(math.isfinite(x) for x in values))
    peak = max(0.0, *values)
    last = values[-1]
    change = [b-a for a,b in zip(values,values[1:])]
    return dict(peak_gain_yi=round(peak,6), end_change_yi=round(last,6),
                surrendered_yi=round(peak-last,6) if peak>0 else None,
                retained_pct=round(100*last/peak,3) if peak>0 else None,
                negative_after_gain=peak>0 and last<0,
                advances=sum(x>0 for x in change), declines=sum(x<0 for x in change),
                note="窗口净增量相对峰值，跌回起点以下可为负。无正峰不算留存。不能证明持仓、兑现或资金去向。")


def continuous(frames, now, *, trade_day):
    """Caller must supply common sample identity and time evidence, not hub totals."""
    _require(now.utcoffset() is not None and all(
        f["sample_at"].utcoffset() is not None and f["oldest_flow_at"].utcoffset() is not None
        and f["sample_at"].astimezone(SHANGHAI).date()==now.astimezone(SHANGHAI).date()
        for f in frames))
    result = intraday_rotation(frames, now, trade_day=trade_day)
    ranks = [{name:i for i,name in enumerate(sorted(f["net_yi"],
                  key=lambda k:(-f["net_yi"][k],k)),1)} for f in frames]
    for row in result["most_improved"] + result["most_reduced"]:
        sector = row["industry"]
        values = [f["net_yi"][sector] for f in frames]
        speed = [60*(b-a)/(new["sample_at"]-old["sample_at"]).total_seconds()
                 for a,b,old,new in zip(values,values[1:],frames,frames[1:])]
        row.update(net_yi=values, ranks=[r[sector] for r in ranks],
                   rates_yi_per_minute=[round(v,5) for v in speed],
                   last_rate_change=round(speed[-1]-speed[-2],5),
                   path=trajectory([v-values[0] for v in values]))
    result.update(times=[f["sample_at"].astimezone(SHANGHAI).isoformat() for f in frames],
                  checked_at=now.isoformat(), unit="亿元", rank_basis="同帧主动净额降序，同值按名称",
                  trade_date=now.astimezone(SHANGHAI).strftime("%Y%m%d"),
                  points=len(frames), chart="line: times × net_yi")
    return result


class _ThemeWindow(_Files):
    """Keep just the five validated data frames during the existing V2 calculation."""
    def __init__(self, cache, now):
        super().__init__(cache, now)
        self.frames = []

    def read(self, *args, **kwargs):
        df = super().read(*args, **kwargs)
        self.frames.append(df.set_index("name", verify_integrity=True))
        return df


def concept_history(cache, now, *, historical_end=None):
    days, versions = calendar(cache,now,historical_end)
    files = _ThemeWindow(cache,now)
    result = _themes(files,days)
    for leader in result["leaders"]:
        matched = [f.loc[leader["theme"]] for f in files.frames]
        _require(len(matched)==5 and len({row.ts_code for row in matched})==1)
        net = [float(row.net_amount) for row in matched]
        pct = [float(row["pct_change"]) for row in matched]
        _require(round(math.fsum(net),4)==leader["net5_yi"])
        leader.update(net_path_yi=net, returns_pct=pct,
                      price_up_net_out_days=sum(p>0 and n<0 for p,n in zip(pct,net)),
                      price_down_net_in_days=sum(p<0 and n>0 for p,n in zip(pct,net)),
                      path=trajectory([0.0]+[math.fsum(net[:i]) for i in range(1,6)]))
    _require(all(_version(p,4<<20)==v for p,v in files.seen.items()))
    checked_calendar(versions)
    return dict(result, data_kind="REAL_LOCAL_CACHE", source="TuShare THS concept flow",
                trade_date=days[-1], updated_at=max(files.stamps).isoformat(),
                checked_at=now.isoformat(), historical=historical_end is not None, live=False,
                units=dict(net_path_yi="亿元",returns_pct="%"), coverage=result["matched"]/result["total"],
                chart="heatmap: leaders × days, net_path_yi, zero-centered",
                note="按最后一日选出的前五，存在事后选择偏差。概念可重叠，不能相加或回测。")


def order_history(cache, code, now, *, historical_end=None):
    from app.strategy.chip_cost import _main_frame
    import pandas as pd

    _require(symbols_for([code],set())==[code])
    dates, files = calendar(cache,now,historical_end)
    days = dates[-20:]
    _require(len(days)==20)
    reader = _Partitions(cache,code,now)
    fields = [f"{side}_{size}_{field}" for side in ("buy","sell")
              for size in ("lg","elg") for field in ("amount","vol")]
    rows = [reader.one("tushare_moneyflow",d,fields,minimum=4000) for d in days]
    _require(all(r[k]>=0 for r in rows for k in fields))
    net = [float(n)/10000 for n in _main_frame(pd.DataFrame(rows))["namt"]]
    _require(len(net)==20 and all(math.isfinite(v) for v in net))
    cumulative = [math.fsum(net[:i]) for i in range(1,21)]
    reader.check()
    checked_calendar(files)
    return dict(data_kind="REAL_LOCAL_CACHE",symbol=code,source="TuShare moneyflow",
                trade_date=days[-1],checked_at=now.isoformat(),days=days,
                updated_at=datetime.fromtimestamp(max(v[3] for v in reader.paths.values())/1e9,
                                                   SHANGHAI).isoformat(),
                coverage=1, unit="亿元", historical=historical_end is not None,live=False,
                net_yi=net,cumulative_yi=cumulative,path=trajectory([0.0]+cumulative),
                chart="bar: days × net_yi; line: days × cumulative_yi",
                note="网站大单加超大单日净额，不能与尾盘估算或概念净额混加。")
