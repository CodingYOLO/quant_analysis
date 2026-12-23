"""Shared V2 request grammar and fail-closed result projections. No providers."""
from datetime import datetime
import math
import re

from mcp_server.batch_output import _checked_day, _name, _number, _require, symbols_for
from mcp_server.freshness import observation
from mcp_server.p0_preview import SHANGHAI, market_state

from mcp_server.v2_request import NAME, SOURCE, criteria
from mcp_server import context_contract


def _count(n, limit=10000):
    return type(n) is int and 0 <= n <= limit


def _selection(scope, complete, keys, custom, funnel):
    """Match the website's ordered masks. Missing rows never enter the first step."""
    steps = []
    before = complete
    for label, after in zip([*keys, *custom], funnel, strict=True):
        steps.append(dict(condition=label, before=before, removed=before-after, remaining=after,
                          retained_pct=round(after * 100 / before, 2) if before else None))
        before = after
    largest = max(step["removed"] for step in steps)
    return dict(missing=scope-complete, coverage_pct=round(complete * 100 / scope, 2),
                rejected=complete-before, steps=steps,
                largest_drop_steps=[i for i, step in enumerate(steps, 1)
                                    if largest and step["removed"] == largest],
                note="从所有条件与排序列均完整的样本开始。最大淘汰按人数，步骤从 1 起，可并列。"
                     "结果依赖条件次序，不能由此推算去掉某一条件后的命中数。")


def _scan(row, args):
    original=criteria(**args)
    keys=row["keys"]
    _require(row["version"]=="v45" and type(keys) is list and len(keys)<=16
             and all(type(k) is str and NAME.fullmatch(k) for k in keys) and len(set(keys))==len(keys)
             and (bool(keys) if original["preset"] else keys==original["keys"])
             and all(row[k]==original[k] for k in ("industry","preset","custom"))
             and NAME.fullmatch(row["order"]))
    n,s,c,h=(row[k] for k in ("factor_rows","scope_rows","complete_rows","matched"))
    funnel=row["funnel"]
    _require(all(_count(i) for i in (n,s,c,h)) and h<=c<=s<=n and n>=4000 and c>0
             and (original["industry"] or n==s) and type(funnel) is list
             and len(funnel)==len(keys)+len(original["custom"]) and all(_count(i) for i in funnel)
             and sorted([c,*funnel],reverse=True)==[c,*funnel] and funnel[-1]==h)
    codes=row["candidates"]
    _require(type(codes) is list and len(codes)==min(5,h) and all(type(c) is str for c in codes)
             and len(set(codes))==len(codes))
    # This exception only applies to the screened list, never arbitrary price or study requests.
    for code in codes:
        if re.fullmatch(r"302[0-9]{3}\.SZ",code):
            _require(row.get("listed_gem_verified") is True)
        else:
            _require(symbols_for([code],set())==[code])
    return dict(version="v45",**dict(original,keys=keys),order=row["order"],factor_rows=n,
                scope_rows=s,complete_rows=c,matched=h,candidates=codes,funnel=funnel,
                selection=_selection(s,c,keys,original["custom"],funnel),
                matched_pct=round(h*100/c,3) if c else None,
                note="按筛选列完整且可排序的样本取交集，funnel 依次为各条件后的剩余数。按排序列降序，"
                     "同分代码升序，最多五只。缺值排除，历史筛选不等于当前入场条件。")


def _day(value):
    _require(type(value) is str and re.fullmatch("[0-9]{8}",value))
    return datetime.strptime(value,"%Y%m%d").date()


def _indicators(raw, n):
    ready={}
    for key,fields,threshold in (("ma","ma5 ma10 ma20 ma60",0),
            ("macd_12_26_9","dif dea hist",34),("boll_20_2","mid upper lower",20),
            ("kdj_9_3_3","k d j",9)):
        vals={}
        for field in fields.split():
            if n < (int(field[2:]) if key=="ma" else threshold):
                continue
            value=raw[key][field]
            _require(_number(value))
            vals[field]=value
        if vals:
            ready[key]=vals
    if n>=34:
        m=ready["macd_12_26_9"]
        _require(abs(2*(m["dif"]-m["dea"])-m["hist"])<=.000251)
    if n>=9:
        k=ready["kdj_9_3_3"]
        _require(abs(3*k["k"]-2*k["d"]-k["j"])<=.000301)
    if n>=20:
        b=ready["boll_20_2"]
        _require(b["lower"]<=b["mid"]<=b["upper"] and b["mid"]==ready["ma"]["ma20"])
    return ready


def _transition(previous, latest):
    # Avoid asserting a crossover when a rounded difference can be zero.
    changes={}
    for family, a, b in (("kdj_9_3_3","k","d"),("macd_12_26_9","dif","dea")):
        if family not in previous or family not in latest:
            continue
        prev=previous[family][a]-previous[family][b]
        now=latest[family][a]-latest[family][b]
        crossing=("indeterminate" if min(abs(prev),abs(now))<=.0001001 else
                  "cross_up" if prev<0<now else "cross_down" if prev>0>now else "no_cross")
        changes[family]=dict(previous_spread=round(prev,4),current_spread=round(now,4),
                             crossing=crossing)
        if a=="dif":
            changes[family]["hist_change"]=round(latest[family]["hist"]-previous[family]["hist"],4)
    if "ma20" in previous.get("ma",{}):
        changes["ma20_difference"]=round(latest["ma"]["ma20"]-previous["ma"]["ma20"],4)
    return changes


def _period_evidence(row):
    """Use only the period's own closed bars. Never reconstruct a price from a rounded ratio."""
    direction = row["direction"]
    side = {"up":1, "down":-1}.get(direction)
    position = row["position"]
    volume = row["volume_vs_prior20"]
    _require(volume is None or volume >= 0)
    _require((row["closed_bars"] >= 21) == (position != "unknown"))
    boundary = {"above_prior_high":"prior20_high", "below_prior_low":"prior20_low"}.get(position)
    evidence = dict(range_test=position,
                    retest_level=row[boundary] if boundary else None,
                    volume_vs_mean=("unknown" if volume is None else "above" if volume>1
                                    else "below" if volume<1 else "at_rounded_mean"))
    # Near-zero rounded spreads do not establish an opposing/supporting signal.
    for family, label in (("macd_12_26_9","macd"), ("kdj_9_3_3","kdj")):
        item = row.get("change_from_previous", {}).get(family)
        spread = item["current_spread"] if item else None
        evidence[label+"_vs_trend"] = (
            "undetermined" if not side or spread is None or abs(spread) <= .0001
            else "supports" if side * spread > 0 else "opposes")
    return evidence


def _trends(item, day):
    _require(item["adjustment"]=="none" and item["closed_through"]==day
             and _count(item["sessions"],530) and item["sessions"]>=22)
    result={}
    for freq in ("D","W","M"):
        row=item["periods"][freq]
        n=row["closed_bars"]
        direction=row["direction"]
        _require(_count(n,item["sessions"]) and type(row["excluded_last_partial"]) is bool
                 and direction in ("up","down","mixed","unknown")
                 and (n>=21 or direction=="unknown"))
        shown=dict(direction=direction,closed_bars=n,excluded_last_partial=row["excluded_last_partial"])
        _require(freq!="D" or n==item["sessions"] and not row["excluded_last_partial"])
        if n:
            _require(_day(row["as_of"])<=_day(day) and (freq!="D" or (row["as_of"]==day and n==item["sessions"])))
            shown["as_of"]=row["as_of"]
            for name in ("distance_ma20_pct","prior20_low","prior20_high","volume_vs_prior20"):
                x=row[name]
                _require(x is None or _number(x))
                shown[name]=x
            if n>=21:
                _require(_number(shown["prior20_low"]) and _number(shown["prior20_high"])
                         and 0<shown["prior20_low"]<=shown["prior20_high"] and shown["distance_ma20_pct"] is not None)
            else:
                _require(shown["prior20_low"] is shown["prior20_high"] is None)
            _require(row["position"] in {"unknown","below_prior_low","above_prior_high","inside"})
            shown["position"]=row["position"]
            if n>=5:
                shown["indicators"]=_indicators(row["indicators"],n)
            if n>=10:
                _require(_day(row["previous_at"])<_day(row["as_of"]))
                shown["previous_at"]=row["previous_at"]
                shown["change_from_previous"]=_transition(
                    _indicators(row["previous"],n-1),shown["indicators"])
            shown["evidence"] = _period_evidence(shown)
        result[freq]=shown
    signs={v["direction"] for v in result.values()}
    verdict=("conflict" if {"up","down"}<=signs else "insufficient" if "unknown" in signs
             else "aligned" if signs in ({"up"},{"down"}) else "mixed")
    _require(item["comparison"]==verdict)
    return dict(comparison=verdict,periods=result,sessions=item["sessions"],adjustment="none",
                unresolved=[f for f,r in result.items() if r["direction"]=="unknown"],
                note="日周月均为已闭合周期，未复权，按最后实际交易日标记。前后两期只可确认一次变化。方向比较收盘与 MA20 斜率。"
                     "高低边界为此前 20 根，不含当期。突破或跌破的边界仅供复核。价格单位元，量比为最新成交量对前20根均量。"
                     "动量对照使用 DIF−DEA、K−D 的方向，不等于新交叉。样本不足不能认定共振。递推指标初始化与短窗可不同。")


def _component(key, item, day, code):
    if item.get("available") is False:
        return dict(available=False,reason="对应分区缺失、样本不足或质量未通过")
    _require(item["available"] is True)
    if key=="periods":
        _require(item["symbol"]==code)
        return dict(available=True,source="Tushare daily",**_trends(item,day))
    if key=="chips":
        vals={k:item[k] for k in ("p15","median","p85","avg","winner","price_vs_avg_pct")}
        _require(item["date"]==day and all(_number(v) for v in vals.values())
                 and 0<vals["p15"]<=vals["median"]<=vals["p85"] and vals["avg"]>0
                 and 0<=vals["winner"]<=100 and item["position"] in ("above","below","inside"))
        return dict(available=True,source="Tushare cyq_perf",**vals,position=item["position"],
                    central70_width_pct_median=round(100*(vals["p85"]-vals["p15"])/vals["median"], 3),
                    note="成本分位与均价为元，获利比例为百分比。中央70%分位跨度按中位成本归一，不能识别单一密集峰或机构成本。")
    _require(key=="flows" and _number(item["prior_five_net_yi"]))
    windows={}
    for count in (1,5,20):
        w=item["windows"][str(count)]
        _require(w["end"]==day and (_day(w["start"])==_day(day) if count==1 else _day(w["start"])<_day(day))
                 and _number(w["net_yi"]) and _count(w["positive_days"],count))
        windows[str(count)]={k:w[k] for k in ("start","end","net_yi","positive_days")}
    one, five, twenty = (windows[str(n)] for n in (1, 5, 20))
    _require(twenty["start"] < five["start"] and
             0 <= five["positive_days"] - one["positive_days"] <= 4 and
             0 <= twenty["positive_days"] - five["positive_days"] <= 15)
    previous_four = round(five["net_yi"] - one["net_yi"], 6)
    return dict(available=True,source="Tushare moneyflow",windows=windows,
                prior_five_net_yi=item["prior_five_net_yi"],
                previous_four_net_yi=previous_four,
                last_vs_previous_four=("unclear" if abs(previous_four)<=.000001 or not one["net_yi"]
                                       else "opposite" if (previous_four>0)!=(one["net_yi"]>0) else "same"),
                recent_minus_prior_five_yi=round(windows["5"]["net_yi"]-item["prior_five_net_yi"],6),
                note="大单加超大单日净额，亿元。近五日含当日，前四日用两项相减。比较相邻两个不重叠五日窗口。不能与尾盘内外盘估算相加。")


def _leaders(data, day, stamp):
    first,last=data["sessions"]
    earlier,later=_day(first["day"]),_day(last["day"])
    _require(last["day"]==day and 0<(later-earlier).days<=31 and earlier.weekday()<5
             and last["sample"]==stamp.isoformat())
    def clean(session):
        at=datetime.fromisoformat(session["sample"])
        _require(at.utcoffset()==stamp.utcoffset() and at.hour==15 and
                 at.date()==_day(session["day"]) and len(session["leaders"])==5)
        output={}
        for i,row in enumerate(session["leaders"],1):
            name=_name(row["industry"])
            n,avg,ratio,coverage=(row[k] for k in ("n","avg_pct","up_ratio","coverage_ratio"))
            _require(name not in output and _count(n) and n>=3 and _number(avg) and -100<avg
                     and _number(ratio) and 0<=ratio<=1 and _number(coverage) and 0<coverage<=1)
            advances=round(n*ratio)
            _require(abs(ratio-advances/n)<=.00000051)
            output[name]=dict(rank=i,n=n,avg_pct=avg,up=advances,up_ratio=ratio,coverage_ratio=coverage)
        _require(list(output)==sorted(output,key=lambda k:(-output[k]["avg_pct"],k)))
        return output
    old,new=clean(first),clean(last)
    retained=[dict(industry=name,rank_gain=old[name]["rank"]-row["rank"],
                   average_change_pp=round(row["avg_pct"]-old[name]["avg_pct"],4),
                   participation_change_pp=round((row["up_ratio"]-old[name]["up_ratio"])*100,2),
                   same_sample_size=old[name]["n"]==row["n"]) for name,row in new.items() if name in old]
    return dict(previous_at=first["sample"],as_of=last["sample"],previous=old,latest=new,
                positive_without_majority=[name for name,row in new.items()
                                           if row["avg_pct"]>0 and 2*row["up"]<=row["n"]],
                rank_up_breadth_down=[r["industry"] for r in retained
                                      if r["rank_gain"]>0 and r["participation_change_pp"]<0],
                entered=[name for name in new if name not in old],left=[name for name in old if name not in new],
                retained=retained,note="连续两次完整收盘，等权涨幅前五。仅比较同名行业名次和参涨率。"
                "进出榜不表示资金转移，同样本量不证明成分相同，映射生效日未知。第五名同涨幅按名称排序。")


def _tail(data, day, stamp):
    base=datetime.fromisoformat(data["base_at"])
    _require(base.utcoffset()==stamp.utcoffset() and base.strftime("%Y%m%d")==day
             and "14:25"<=base.strftime("%H:%M")<"14:45" and stamp.hour==15
             and stamp.strftime("%Y%m%d")==day and datetime.fromisoformat(data["as_of"])==stamp)
    groups,pairs=data["groups"],data["pairs"]
    counts={k:data["counts"][k] for k in ("improved","unchanged","deteriorated","still_negative",
        "ended_zero","positive_from_negative","positive_from_zero","positive_from_positive")}
    _require(_count(groups) and _count(pairs,20000) and 0<groups*3<=pairs
             and all(_count(v,groups) for v in counts.values())
             and counts["improved"]+counts["unchanged"]+counts["deteriorated"]==groups
             and sum(counts.values())==groups+counts["improved"])
    example=data["counterexample"]
    _require((example is None)==(counts["still_negative"]==0))
    if example is not None:
        n=example["n"]
        start,end,delta=[example[k] for k in ("start_yi","end_yi","delta_yi")]
        _require(_count(n,pairs) and n>=3 and all(_number(x) for x in (start,end,delta))
                 and start<end<0 and delta>0 and round(end-start,2)==delta)
        example=dict(industry=_name(example["industry"]),n=n,start_yi=start,end_yi=end,delta_yi=delta)
    return dict(groups=groups,pairs=pairs,base_at=base.isoformat(),as_of=stamp.isoformat(),
                counts=counts,counterexample=example,
                note="网站尾盘内外盘估算，亿元，按行业两端先各舍入至百分位。仅含两端同股且至少三只的行业。"
                     "改善后的净流入、仍为负和恰为零分列。没有改善样本时无法判断。不能据此认定连续流入。")


def _close_comparison(parts):
    """Derive contrasts strictly from the filtered, date-checked parts."""
    indices = parts.get("indices", {})
    if indices.get("available"):
        for row in indices["series"].values():
            row["distance_ma20_pct"] = round(100*(row["close"]/row["ma20"]-1), 3)
            row["day_vs_20d"] = ("unclear" if not row["pct1"] or not row["pct20"]
                                 else "opposite" if row["pct1"]*row["pct20"]<0 else "same")
    themes = parts.get("themes", {})
    if themes.get("available"):
        up, inflow, both = (themes[k] for k in ("up", "inflow", "up_and_inflow"))
        themes["today_counts"] = dict(up_inflow=both, up_nonpositive=up-both,
                                     nonup_inflow=inflow-both,
                                     nonup_nonpositive=themes["matched"]-up-inflow+both)
        for rank, row in enumerate(themes["leaders"], 1):
            prev = round(row["net5_yi"]-row["net_yi"], 4)
            row.update(rank=rank, rank_gain=row["prior_rank"]-rank, previous_four_net_yi=prev,
                       day_vs_prior_four=("unclear" if abs(prev)<=.0001 or not row["net_yi"]
                                          else "opposite" if prev*row["net_yi"]<0 else "same"))
        themes["note"] += (" 当日四组只含五日配对概念，非正含零。名次对比前一日，前四日净额为舍入后差值。"
                          "概念上涨数量不代表成分股上涨数量。")


def project(body, kind, args, now):
    required,_=context_contract.request(kind,args)
    _require(body["data_kind"]=="REAL" and body["source"]==SOURCE and body["live"] is False
             and body["kind"]==kind and body["required"]==sorted(required))
    day=_checked_day(body,now).strftime("%Y%m%d")
    checked=now.astimezone(SHANGHAI)
    at=datetime.fromisoformat(body["generated_at"])
    _require(at.utcoffset()==checked.utcoffset() and at<=datetime.fromisoformat(body["query_time"])
             and at.strftime("%Y%m%d%H%M%S")>=day+"150000")
    _require(observation("screen" if kind=="scan" else "daily",now=checked,required_day=day,
                         actual_day=body["actual_day"])["usable"])
    result=dict(source=SOURCE,data_kind="REAL",live=False,available=True,
                trade_date=body["trade_date"],market_state=market_state(checked,body["today_open"])["market_state"],
                generated_at=at.isoformat(),checked_at=checked.isoformat(timespec="seconds"),
                time_basis="已完成交易日缓存，generated_at 为基准分区修改时间")
    data=body["result"]
    if kind=="context":
        _require(body["actual_day"] == day)
        parts=context_contract.project(data,args,day,checked,at)
        _close_comparison(parts)
        return dict(result,parts=parts,time_basis="最新完整收盘。各项 partition_at 为所用文件的最晚修改时间，非行情或公告时间。")
    if kind=="rotation":
        result.update(source="Web closed session · industry leaders",time_basis="两个收盘采样时刻")
        return dict(result,**_leaders(data,day,at))
    if kind=="tail":
        result.update(source="Web closed session · matched industry estimates",time_basis="起点与收盘采样")
        return dict(result,**_tail(data,day,at))
    if kind=="scan":
        return dict(result,**_scan(data,args))
    if kind=="study":
        _require(data["symbol"]==args["code"] and symbols_for([args["code"]],set())==[args["code"]] and set(data["parts"])==set(args["parts"]))
        parts={}
        for k in args["parts"]:
            try:
                parts[k]=_component(k,data["parts"][k],day,args["code"])
                if not parts[k]["available"]:
                    continue
                category={"chips":"chips","periods":"indicators","flows":"daily_flow"}[k]
                stamp=datetime.fromisoformat(data["modified_at"][k])
                _require(stamp.utcoffset()==checked.utcoffset() and stamp<=datetime.fromisoformat(body["query_time"])
                         and stamp.strftime("%Y%m%d%H%M%S")>=day+"150000"
                         and observation(category,now=checked,required_day=day,
                                         actual_day=body["actual_day"],stamp=stamp.timestamp())["usable"])
                parts[k]["partition_at"]=stamp.isoformat()
            except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError,IndexError):
                parts[k]=dict(available=False,reason="该模块的数据、分区时间或口径未通过核验")
        return dict(result,code=args["code"],parts=parts,available=any(v["available"] for v in parts.values()))
    days=data["days"]
    ids=[_day(r["day"]) for r in days]
    _require(len(days)==6 and sorted(set(ids))==ids and days[-1]["day"]==day)
    for r in days:
        _require(_number(r["amount_yi"]) and r["amount_yi"]>0 and _count(r["included"]) and r["included"]>=4000)
    sizes=[r["included"] for r in days]
    _require(min(sizes)>=.95*max(sizes) and all(d.weekday()<5 for d in ids)
             and (ids[-1]-ids[0]).days<=31)
    totals=[r["amount_yi"] for r in days]
    reference=math.fsum(totals[:-1])/5
    return dict(result,source="Tushare daily · 沪深两市",amount_yi=totals[-1],previous_yi=totals[-2],
                ratio_to_previous=round(totals[-1]/totals[-2],4),mean_prior5_yi=round(reference,4),
                ratio_to_prior5=round(totals[-1]/reference,4),included=days[-1]["included"],
                first_reference_day=days[0]["day"],previous_day=days[-2]["day"],
                min_included=min(sizes),max_included=max(sizes),
                note="沪深股票缓存收盘成交额，亿元，剔除北交所。样本上下限只说明连续性，未核交易所全量覆盖。不可与盘中累计额直接相比。")
