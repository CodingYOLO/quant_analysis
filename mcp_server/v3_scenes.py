"""Recipient-side joins. Only the existing, independently projected V2 responses."""
from datetime import datetime
import math

from mcp_server import batch_output as out

# Fixed second read, gated on the same owner and the intersection of BOTH grants.
OPTIONS = {
    "study": ("with_bars", frozenset({"daily_bars"}),
              "同时取同股未复权十日K并核对关键位、推进效率。已取日K无需重复查询。"),
    "context": ("with_breadth", frozenset({"last_breadth","overview_context"}),
                "同时核对同日收盘广度和指数、概念分歧。需要行业详榜时改用市场概览取广度。"),
    "tail": ("with_leaders", frozenset({"close_industry","close_flow"}),
             "同时取两端同窗口的行业涨幅榜及主动净额增减榜，对照全样本。"),
}


def read(api, kind, args):
    if kind=="study":
        return api.technical(args["code"], {"daily_bars"})
    if kind=="context":
        return api.last_close()
    if kind=="tail":
        return api.research({"close_industry","close_flow"})
    raise ValueError("Unsupported join")


def _stock(result, daily):
    bars = daily["bars"]
    close = bars[-1]["close"]
    values = [b["close"] for b in bars]
    path = math.fsum(abs(b-a) for a,b in zip(values,values[1:]))
    evidence = dict(intervals=9, signed_efficiency=round((close-values[0])/path,4) if path else None,
                    note="十根未复权日K，净位移除以逐日收盘绝对变动和。横盘无定义。价格单位元。")
    parts = result["parts"]
    periods = parts.get("periods",{})
    if periods.get("available"):
        ma = periods["periods"]["D"]["indicators"]["ma"]
        out._require(periods["partition_at"]==daily["generated_at"])
        for n in (5,10):
            out._require(math.isclose(math.fsum(values[-n:])/n, ma[f"ma{n}"], abs_tol=.00011, rel_tol=0))
        evidence["ma5_ma10_verified"] = True
    chips = parts.get("chips",{})
    if chips.get("available"):
        out._require(abs(100*(close/chips["avg"]-1)-chips["price_vs_avg_pct"])<=.06)
        evidence["chip_levels"] = dict(chart="interval", unit="元", fields=["p15","median","p85"],
                                       note="成本分位带，缺密度时禁止画成筹码峰。")
    return dict(daily=daily, evidence=evidence,
                chart=dict(kind="candlestick",data="daily.bars",x="period_end",
                           y=["open","high","low","close"],unit="元",adjustment="none"))


def _context(result, breadth):
    sign = breadth["net_advances"]
    flags = {}
    parts = result["parts"]
    if parts.get("indices",{}).get("available"):
        for code,item in parts["indices"]["series"].items():
            flags[code] = ("opposite" if sign*item["pct1"]<0 else
                           "same" if sign*item["pct1"]>0 else "flat_or_tied")
    matrix = None
    if parts.get("themes",{}).get("available"):
        g = parts["themes"]["today_counts"]
        matrix = dict(kind="heatmap", columns=["净流入","净额非正"],rows=["上涨","涨幅非正"],
                      values=[[g["up_inflow"],g["up_nonpositive"]],
                              [g["nonup_inflow"],g["nonup_nonpositive"]]],unit="个概念")
    return dict(breadth=breadth, index_vs_net_advances=flags, chart=matrix,
                note="指数方向与样本涨跌家数差比较，权重不同。概念可能重叠，不能当作股票家数。")


def _tail(result, sectors):
    rotation = sectors["rotation"]
    out._require(result["as_of"]==sectors["as_of"] and
                 all(rotation[k]==result[k] for k in ("base_at","pairs","groups")))
    for key,count in (("increases","improved"),("decreases","deteriorated")):
        out._require(len(rotation[key])==min(5,result["counts"][count]))
    matched = {r["industry"]:r for k in ("increases","decreases") for r in rotation[k]}
    rows = []
    for item in sectors["rankings"]["industry_strength"]:
        flow = matched.get(item["industry"])
        rows.append(dict(industry=item["industry"], majority_up=item["up_ratio"]>.5,
                         on_delta_list=flow is not None,
                         end_positive=flow["end_yi"]>0 if flow else None,
                         increased=flow["delta_yi"]>0 if flow else None))
    return dict(sectors=sectors, leaders=rows,
                chart=dict(kind="dumbbell",groups=["rotation.increases","rotation.decreases"],
                           series=["start_yi","end_yi"],unit="亿元"),
                note="价格与资金各有分母。未入资金榜是未知。只有两帧，不连成盘中连续曲线。")


def project(result, body, kind, now):
    if kind=="study":
        second = out.daily(body, result["code"], {"daily_bars"}, now)
        combine = _stock
    elif kind=="context":
        second = out.closed(body, {"last_breadth"}, now)
        combine = _context
    elif kind=="tail":
        second = out.closed(body, {"close_industry","close_flow"}, now)
        combine = _tail
    else:
        raise ValueError("Unsupported join")
    out._require(second["available"] and result["trade_date"]==second["trade_date"]
                 and result["checked_at"]==second["checked_at"])
    return dict(available=True,trade_date=result["trade_date"],checked_at=result["checked_at"],
                **combine(result,second))


def etfs(batch):
    funds = [r for r in batch["rows"] if r["symbol"] in out.ETF_CODES]
    if not funds:
        return batch
    valid = [r for r in funds if r["available"]]
    times = [datetime.fromisoformat(r["as_of"]) for r in valid]
    skew = (max(times)-min(times)).total_seconds() if times else None
    sample = dict(requested=len(funds), included=len(valid), time_spread_seconds=skew,
                  missing=[r["symbol"] for r in funds if not r["available"]],
                  comparable=len(valid)>=2 and skew<=10,
                  note="只比ETF价格涨跌幅，非份额、净值、申赎或指数收益。单位百分点。")
    if sample["comparable"]:
        ranked = sorted(valid,key=lambda r:(-r["pct_chg"],r["symbol"]))
        sample.update(order=[r["symbol"] for r in ranked],
                      spread_pp=round(ranked[0]["pct_chg"]-ranked[-1]["pct_chg"],4))
    return dict(batch, etf_comparison=sample)
