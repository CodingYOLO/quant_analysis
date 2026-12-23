"""Offline analysis of bounded V3 evidence. No data acquisition or new MCP grants."""
import math
from statistics import median

from mcp_server.closed_research import _require


def compare(day, candidates, studies):
    """Join pool rows to independently checked daily prices, cost bands and order totals."""
    from app.strategy.sector_attribution import _diverge
    _require(type(day) is str and len(day)==8 and 0<len(candidates)<=100 and
             len({r["code"] for r in candidates})==len(candidates) and
             set(studies)<={r["code"] for r in candidates})
    results=[]
    for r in candidates:
        code=r["code"]
        data=studies.get(code,{})
        row=dict(code=code,rank=r["rank"],industry=r["industry"],missing=[])
        results.append(row)
        tech=data.get("technical")
        if not tech:
            row["missing"].append("daily")
            continue
        _require(tech["trade_date"]==day and tech["symbol"]==code and tech["live"] is False
                 and tech["adjustment"]=="qfq" and tech["anchor"]==day
                 and tech["data_kind"]=="REAL_LOCAL_CACHE")
        bars=tech["periods"]["D"]["history"]
        _require(len(bars)>=21 and bars[-1]["end"]==day and
                 [b["end"] for b in bars]==sorted({b["end"] for b in bars}))
        close=bars[-1]["close"]
        _require(abs(close-r["metrics"]["close"])<=.001)
        movement=tech["periods"]["D"]["movement"]
        ret5=100*(close/bars[-6]["close"]-1)
        row.update(price=close,ret5_qfq_pct=round(ret5,4),levels=tech["levels"],
                   trend=tech["alignment"],movement=movement)
        if movement.get("available"):
            row["breakout_20"]=close>movement["prior_high"]
        chip=data.get("chip")
        if not chip or not chip["available"]:
            row["missing"].append("chips")
        else:
            _require(chip["date"]==day and chip["symbol"]==code and
                     0<chip["p15"]<=chip["median"]<=chip["p85"] and 0<=chip["winner"]<=100)
            row["cost"]={k:chip[k] for k in ("p15","median","p85","winner")}
        flow=data.get("flow")
        if not flow:
            row["missing"].append("orders")
            continue
        _require(flow["data_kind"]==tech["data_kind"] and flow["symbol"]==code and flow["live"] is False
                 and flow["trade_date"]==day and flow["days"]==[b["end"] for b in bars[-20:]]
                 and len(flow["net_yi"])==20 and flow["unit"]=="亿元"
                 and all(math.isfinite(v) for v in flow["net_yi"]))
        net=flow["net_yi"]
        recent=math.fsum(net[-5:])
        previous=math.fsum(net[-10:-5])
        row.update(last_5_yi=round(recent,5),prior_5_yi=round(previous,5),
                   delta_5_yi=round(recent-previous,5),
                   negative_to_positive=previous<0<recent,
                   improved_still_negative=previous<recent<0,
                   divergence_rule_hit=bool(_diverge(recent,ret5)["tag"]))
    valid=[r for r in results if "last_5_yi" in r]
    return dict(trade_date=day,requested=len(candidates),paired=len(valid),rows=results,
                median_ret5_qfq_pct=median(r["ret5_qfq_pct"] for r in valid) if valid else None,
                note="近五日与此前五日不重叠。只用同一证券、交易日、连续20根前复权日线和大单加超大单净额。"
                     "背离沿用网站阈值，价格变化超过1个百分点且与资金反向。不能据此识别交易者或因果。")


def analogues(study, *, window=10, horizon=5, count=5):
    """Find non-overlapping closed price paths. Outcomes never participate in selection."""
    import pandas as pd
    from app.backtest.factor_efficacy import _fwd_return
    _require(type(window) is int and 5<=window<=20 and type(horizon) is int and 1<=horizon<=20
             and type(count) is int and 1<=count<=10 and study["live"] is False
             and study["adjustment"] in ("qfq","指数原值") and
             study["data_kind"] in ("MOCK","REAL_LOCAL_CACHE"))
    bars=study["periods"]["D"]["history"]
    dates=[r["end"] for r in bars]
    prices=[r["close"] for r in bars]
    _require(2*window+horizon+2<=len(bars)<=120 and dates==sorted(set(dates))
             and dates[-1]==study["trade_date"] and all(math.isfinite(v) and v>0 for v in prices))
    def path(i):
        return [100*(prices[j]/prices[i]-1) for j in range(i+1,i+window+1)]
    target=len(bars)-window-1
    ref=path(target)
    distances=[]
    for i in range(target-window-horizon):
        distance=math.sqrt(math.fsum((a-b)**2 for a,b in zip(path(i),ref))/window)
        distances.append((distance,i))
    chosen=[]
    for distance,i in sorted(distances):
        if all(abs(i-start)>window+horizon for _,start in chosen):
            chosen.append((distance,i))
            if len(chosen)==count:
                break
    panel=pd.DataFrame([prices])
    outcomes=[]
    for distance,i in chosen:
        end=i+window
        value=float(_fwd_return(panel,end,horizon).iloc[0])
        outcomes.append(dict(start=dates[i],matched_through=dates[end],outcome_end=dates[end+horizon],
                             rmse_pp=round(distance,5),forward_pct=round(value,4)))
    return dict(symbol=study["symbol"],data_kind=study["data_kind"],source=study["source"],
                trade_date=dates[-1],target_start=dates[target],window=window,horizon=horizon,
                candidates=len(distances),selected=len(outcomes),outcomes=outcomes,
                note="按归一化累计涨跌幅路径的均方根差匹配。各段和后续观察期互不重叠，全部在目标窗口之前。"
                     "仅作历史类比，忽略交易成本与可成交性。样本经选择，不代表胜率、因子有效性或策略回测。")
