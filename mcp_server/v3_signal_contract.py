"""Closed request grammar and recipient projections. No provider or Web imports."""
import base64
from datetime import datetime
from hashlib import sha256
import json
import math
import re

from mcp_server import v3_pool_contract as pool, v3_research_contract as studies
from mcp_server.v2_request import SOURCE, _require

PATH = "/api/mcp/v3/signals"
HEADER = "X-AStock-Signals"
TOOLS = {"research_candidates": "diagnose", "research_intraday": "intraday"}
SCOPES = frozenset({"v33_diagnose", "v34_intraday"})
CLOSED = pool.GRANTS | studies.GRANTS["stock"] | {"v2_chips", "v2_flows", "v33_diagnose"}
LIVE = pool.GRANTS | {"v34_intraday", "market", "quotes", "research", "flow"}
PRESETS = ("trendpull", "mainrise", "reso", "flow")
CHECKS = PRESETS + ("shrink10", "shrink20", "platform", "ambush", "breakout", "pullback",
                    "flow_follow", "reversal", "bull_div", "bear_div")
SCORE = ("rps70", "above20", "slope_up", "orders5_in", "strong_sector", "profitable_growth")
SORT = ("score", "rps120", "ret5", "net5", "distance20")
DEFAULTS = dict(strategy="all", sort_by="score", ascending=False, limit=10, cursor="")
METRICS = ("close ma5 ma10 ma20 ma60 rps120 ret5 ret20 ma20_slope distance20 volume_ratio "
           "main_net_amount main_net_3d net5 prior5 net20 positive5 inst_net_yi roe netprofit_yoy "
           "p05 p15 p50 p85 p95 average_cost winner_pct width_pct nonwinner_pct winner_delta20_pp width_delta20_pp "
           "roe_yr dt_netprofit_yoy debt_to_assets "
           "ambush_flow ambush_position ambush_volume ma_structure").split()
DEPTH = ("bars support_low support_high resistance_low resistance_high lps lps_level "
         "days_since_sos confirmed_dims observed_dims").split()
SCOUT = ("shrink_pullback_ma20","platform_breakout","breakout_high_20")
DEPTH += [key+"_"+stat for key in SCOUT for stat in ("n","t5_pct","score")]
SOURCES = {"factor_table","tushare_daily","tushare_adj_factor","tushare_moneyflow",
           "tushare_cyq_perf_all","bull_signal_table"}
NOTE = ("仅限指定池，复用站内 v45。trendpull/mainrise/reso/flow 为网站预设，shrink10/20 为缩量回踩，"
        "platform 为平台突破，ambush 为日暗流，breakout/pullback/flow_follow/reversal 为股票池前置规则。"
        "bull_div 为五日资金正且价格跌超1%，bear_div 相反。score 为六项已确认各1分，缺项未知，非网站重点分或胜率。"
        "评分依次为RPS120≥70、收盘>MA20、MA20斜率>0、净额5日>0、行业强、ROE≥8%且净利同比正。"
        "review_if 是后续复核条件，overhead_cost_interval 仅为中位至P85高于现价部分。辅助共振只计已知维度，不套完整评级。大单含超大单，近五日与前五日不重叠。前复权关键位以收盘日为锚，"
        "失守最近支撑下沿或资金转弱时复核。P15–85 是估算分位，nonwinner_pct 是未获利比例，不能推断精确筹码峰。"
        "winner_delta20_pp及width_delta20_pp是相对20个交易日前的两个端点变化，单位百分点。ROE为单季，roe_yr为年报。"
        "单股且完整150日另算最近60日三类策略，次日开盘至T+5收盘，n<4不评级，含重叠、未扣成本，不作预测。财务为 v45 因子快照，无确切报告期不得称最新财报。")


# Compact, bounded evidence sent alongside the original rows. P50 is a median,
# even though the site's display label calls it a large holder average.
LEVEL_KEYS = ("MA10","MA20","MA60","20日低","20日高","60日低","60日高","筹码下沿","主力平均成本","筹码上沿")
LEVEL_LABELS = (*LEVEL_KEYS[:7],"成本P05","成本P50","成本P95")
TESTS = ("tested_prior_band","closed_below","closed_above_or_at_upper","shrink","lower_shadow",
         "at_or_above_ma20","rising_ma20","pierced_lower","above_prior_high")
DETAIL_NOTE = ("大单窗口只计连续完整日。前两日、中两日、末日互不重叠。正负与零日分别计。"
               "多档价带含当日成本分位，方法数不等于独立证据数。原支撑字段沿用纯价格带。"
               "回踩对照前一交易日价带，不用当日新低反证支撑。窄带按原站上下扩1%。"
               "质量分沿用网站0至100分，参考MA20距离、量比、下影和斜率，独立于六项评分。"
               "仅缩量、收复上沿、MA20不失且上行才标注承接观察，破下沿后收回单列。"
               "未触带或证据不齐不可认定承接。筹码分位不是成交峰，日线不证明盘中买方身份。")


def enrich(candidate, pack, day):
    code, stats, setup = pack
    _require(candidate["code"]==code)
    m = candidate["metrics"]
    count,neg,zero,early,middle = stats
    _require(type(count) is int and 0<=count<=20)
    for field,window in (("main_net_amount",1),("main_net_3d",3),("net5",5),
                         ("positive5",5),("prior5",10),("net20",20)):
        _require((m[field] is not None)==(count>=window))
    if count>=5:
        _require(all(type(x) is int and 0<=x<=5 for x in (neg,zero,m["positive5"]))
                 and neg+zero+m["positive5"]==5 and finite(early) and finite(middle)
                 and abs(m["net5"]-m["main_net_3d"]-early)<1e-6
                 and abs(m["main_net_3d"]-m["main_net_amount"]-middle)<1e-6)
    else:
        _require(all(x is None for x in stats[1:]))
    candidate["orders"] = dict(continuous_days=count,negative5=neg,zero5=zero,
                               first_two_of_five_yi=early,middle_two_of_five_yi=middle,
                               final_day_yi=m["main_net_amount"])
    candidate["levels_with_cost"] = candidate["pullback"] = None
    if setup is None:
        return
    sup,res,obs = setup
    bands = {}
    for side,items in (("support",sup),("resistance",res)):
        _require(type(items) is list and len(items)<=3)
        bands[side]=[]
        for low,high,ids in items:
            _require(finite(low) and finite(high) and 0<low<=high and type(ids) is list
                     and 1<=len(ids)<=len(LEVEL_KEYS) and len(set(ids))==len(ids)
                     and all(type(i) is int and 0<=i<len(LEVEL_KEYS) for i in ids))
            bands[side].append(dict(low=low,high=high,methods=[LEVEL_LABELS[i] for i in ids],
                                    distance_mid_pct=round(100*((low+high)/2/m["close"]-1),3)))
    candidate["levels_with_cost"]=bands
    if obs is None:
        return
    date,low,high,score,ratio,slope,location,bits = obs
    _require(type(date) is str and re.fullmatch("[0-9]{8}",date) and date<day
             and datetime.strptime(date,"%Y%m%d").weekday()<5
             and all(finite(v) for v in (low,high,score,ratio,slope)) and 0<low<=high
             and 0<=score<=100 and ratio>=0 and (location is None or finite(location) and 0<=location<=1))
    checks = states(TESTS,bits)
    passed = set(checks["passed"])
    _require(not checks["missing"] and ("closed_below" in passed)==(m["close"]<low)
             and ("closed_above_or_at_upper" in passed)==(m["close"]>=high))
    state = ("support_lost" if "closed_below" in passed else
             "not_tested" if "tested_prior_band" not in passed else
             "undercut_recovered" if "pierced_lower" in passed else
             "shrink_reclaim_watch" if {"closed_above_or_at_upper","shrink","at_or_above_ma20",
                                         "rising_ma20"}<=passed else "test_unconfirmed")
    candidate["pullback"]=dict(prior_session=date,prior_low=low,prior_high=high,quality_100=score,
                               volume_vs_prior5=ratio,ma20_slope_3_pct=slope,close_in_range=location,
                               state=state,checks=checks)
    candidate["review_if"]["close_below_prior_band"]=low


def required(args):
    return CLOSED if args["kind"] == "diagnose" else LIVE


def stock_code(code):
    """Use the already deployed stock grammar, without the Mac-only transport."""
    return studies.normalize("research_price_history", {"kind":"stock","code":code})["code"]


def normalize(name, raw):
    _require(name in TOOLS and type(raw) is dict and "kind" not in raw)
    kind = TOOLS[name]
    if kind == "intraday":
        a = {"minutes": 5, **raw}
        _require(set(a) == {"symbols","minutes"} and type(a["minutes"]) is int
                 and a["minutes"] in (5,15,30))
        codes = a["symbols"]
        _require(type(codes) is list and 1 <= len(codes) <= 8 and all(type(c) is str for c in codes)
                 and len(set(codes)) == len(codes) and all(stock_code(c)==c for c in codes))
    else:
        a = {**DEFAULTS, **raw}
        _require(set(a) == set(DEFAULTS) | {"symbols"} and type(a["symbols"]) is list
                 and 1 <= len(a["symbols"]) <= pool.MAX_POOL and a["sort_by"] in SORT
                 and a["strategy"] in ("all", *CHECKS) and type(a["ascending"]) is bool
                 and type(a["limit"]) is int and 1 <= a["limit"] <= 20
                 and type(a["cursor"]) is str and re.fullmatch(r"(?:[1-9][0-9]?\.[a-f0-9]{24})?", a["cursor"]))
        a["symbols"] = [pool.norm(s) for s in a["symbols"]]
    return dict(a,kind=kind)


def encode(args):
    kind = args["kind"]
    name = next((k for k,v in TOOLS.items() if v==kind), None)
    _require(normalize(name,{k:v for k,v in args.items() if k!="kind"}) == args)
    b = json.dumps(args,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
    _require(len(b) <= 4500)
    return base64.urlsafe_b64encode(b).decode()


def decode(value):
    _require(type(value) is str and 0 < len(value) <= 6000)
    args = json.loads(base64.b64decode(value,altchars=b"-_",validate=True).decode())
    _require(type(args) is dict and encode(args)==value)
    return args


def tag(args, day, revision):
    clean = dict(args,cursor="") if args["kind"]=="diagnose" else args
    return sha256((encode(clean)+day+revision).encode()).hexdigest()[:24]


def finite(x):
    return type(x) in (int,float) and math.isfinite(x) and abs(x)<1e16


def unpack(keys, values):
    _require(type(values) is list and len(values)==len(keys) and all(x is None or finite(x) for x in values))
    return dict(zip(keys, values))


def states(keys, flags):
    _require(type(flags) is str and len(flags)==len(keys) and set(flags)<=set("10?"))
    return {label:[k for k,x in zip(keys,flags) if x==val]
            for val,label in zip("10?",("passed","failed","missing"))}


def projection(data, args, day):
    resolved, rows = data["resolved"], data["rows"]
    _require(type(resolved) is list and len(resolved)==len(args["symbols"]) and type(rows) is list
             and re.fullmatch("[0-9a-f]{24}",data["revision"]))
    key = tag(args,day,data["revision"])
    _require(data["id"]==key and (not args["cursor"] or args["cursor"].endswith("."+key)))
    members, unresolved, duplicates = {}, [], []
    for i,(token,code) in enumerate(zip(args["symbols"],resolved),1):
        if code in ("ambiguous","absent","invalid"):
            unresolved.append(dict(position=i,reason=code))
            continue
        _require(type(code) is str and pool.CODE.fullmatch(code) and stock_code(code)==code)
        if code in members:
            duplicates.append(i)
        members.setdefault(code,[]).append(token)
    n = data["matched"]
    start = int(args["cursor"].split(".")[0]) if args["cursor"] else 0
    _require(type(n) is int and 0<=n<=len(members) and (not start or start<n)
             and len(rows)==min(args["limit"],n-start))
    result, seen = [], set()
    last_sort = None
    for code,name,industry,metrics,checks,score,depth in rows:
        _require(code in members and code not in seen and type(name) is str and (not name or pool.TEXT.fullmatch(name))
                 and all(q in (code,code[:6]) or q==pool.norm(name) for q in members[code]))
        seen.add(code)
        _require(type(industry) is str and (not industry or studies.LABEL.fullmatch(industry)))
        m = unpack(METRICS,metrics)
        signals = states(CHECKS,checks)
        points = states(SCORE,score)
        extra = unpack(DEPTH,depth)
        _require(m["close"]>0 and (args["strategy"]=="all" or args["strategy"] in signals["passed"])
                 and all(m[k] is None or 0<=m[k]<=100 for k in ("rps120","winner_pct","nonwinner_pct"))
                 and extra["lps"] in (None,0,1))
        score_value = len(points["passed"]) if args["sort_by"]=="score" else m[args["sort_by"]]
        order = (score_value is None,(1 if args["ascending"] else -1)*(score_value or 0),code)
        _require(last_sort is None or last_sort<order)
        last_sort = order
        if m["p50"] is not None:
            _require(0<m["p15"]<=m["p50"]<=m["p85"] and m["average_cost"]>0)
        # Only deterministic levels and explicit failed conditions. Do not claim a forecast.
        support = extra["support_low"]
        threats = {}
        if support:
            threats["close_below_support"] = support
        if m["ma20"]:
            threats["close_below_ma20"] = m["ma20"]
        if m["net5"] is not None and m["net5"]>0:
            threats["net5_at_or_below_yi"] = 0
        band = None
        if m["p85"] and m["p50"] and m["close"]<m["p85"]:
            band = [max(m["close"],m["p50"]),m["p85"]]
        result.append(dict(rank=start+len(result)+1,code=code,name=name,industry=industry,
                           metrics=m,signals=signals,score=len(points["passed"]),evidence=points,
                           structure=extra,review_if=threats,overhead_cost_interval=band,
                           evidence_count=len(SCORE)-len(points["missing"]),missing=[k for k,v in {**m,**extra}.items() if v is None]))
    supplement = data.get("supplement")
    if supplement is not None:
        _require(type(supplement) is list and len(supplement)==len(result))
        for candidate,pack in zip(result,supplement):
            enrich(candidate,pack,day)
    end = start+len(result)
    _require(type(data["unknown"]) is int and 0<=data["unknown"]<=len(members)-n
             and type(data["universe"]) is int and 4000<=data["universe"]<=10000)
    return dict(available=bool(result),unique=len(members),unresolved=unresolved,duplicate_positions=duplicates,
                matched=n,unknown=data["unknown"],rejected=len(members)-n-data["unknown"],candidates=result,
                next_cursor=f"{end}.{key}" if end<n else None,source="Web v45 + daily/adj + moneyflow + cyq_perf + bull signals",
                factor_rows=data["universe"],units="价格/成本元，净额亿元，涨跌/财务/跨度/斜率%，量比倍，RPS百分位",
                note=NOTE+(DETAIL_NOTE if supplement is not None else "旧响应未核对连续三日及零值天数，不做分段归因。"))


def project(body,args,now):
    from mcp_server.batch_output import _checked_day
    from mcp_server.p0_preview import SHANGHAI, market_state
    local = now.astimezone(SHANGHAI)
    _require(local.utcoffset() is not None and body["kind"]=="signals" and body["source"]==SOURCE
             and body["data_kind"]=="REAL" and body["required"]==sorted(required(args)))
    day = _checked_day(body,now).strftime("%Y%m%d")
    live = args["kind"]=="intraday"
    _require(body["live"] is live and body["actual_day"]==day)
    data = body["result"]
    query = datetime.fromisoformat(body["query_time"])
    stamp = datetime.fromisoformat(body["generated_at"])
    _require(stamp.utcoffset()==local.utcoffset() and stamp<=query)
    if live:
        return intraday_projection(body,args,local,day)
    from mcp_server.freshness import observation
    _require(stamp.strftime("%Y%m%d%H%M%S")>=day+"150000" and
             observation("screen",now=local,required_day=day,actual_day=day)["usable"])
    out = projection(data,args,day)
    times = data["times"]
    _require(type(times) is dict and times.keys()<=SOURCES and {"factor_table","tushare_daily"}<=times.keys())
    for s in times.values():
        t = datetime.fromisoformat(s)
        _require(t.utcoffset()==local.utcoffset() and t<=stamp)
    return dict(out, data_kind="REAL",live=False,trade_date=body["trade_date"],selection=args,
                generated_at=stamp.isoformat(),checked_at=local.isoformat(),file_times=times,
                market_state=market_state(local,body["today_open"])["market_state"])


TRIGGERS = ("reclaim20","volume_breakout","resilient","surge","oversold","ambush_daily")
FLOW_STATS = ("peak_gain_yi","end_change_yi","surrendered_yi","retained_pct","advances","declines")
QUOTE = ("tick","price","prev_close","amount_yuan","inner","outer","vol")
HINTS = ("volume_ratio","turnover","last_ma20","last_high20","rsi14_live")
FLOW_METHOD = "signed_interval_volume_vwap_v1"
LIVE_NOTE = ("仅连续交易的指定池。时间轴为北京时间，金额亿元，价格元，量比倍，换手率%，内外盘和挂单量为源端原值。"
             "last_crossings 为最近六次越过前收均线或高点，首列是 times 从0开始的下标。"
             "五档是瞬时挂单，不是成交。窗口从零累计。分段成交额乘内外盘净增量占成交量增量的比例，估算主动净额，非逐笔或机构资金。"
             "site_shape 是原站规则对窗口内累计路径的描述，accel 仅代表后段均值明显高于前段，实际速率变化另看 pace_change_yi_min。"
             "留存率是净额增量/正峰，回吐不代表真实兑现。行情和行业使用各自全窗交集，行业按前收映射。"
             "K线仅为采样OHLC，不是标准分钟线。路径效率=净位移/绝对路径，成交速度比=后段/前段。"
             "收回昨MA20、量比≥1.5破昨20日高、负均值中不跌均为观测。急拉与超卖仅当帧，暗流仅日线前置。"
             "风险条件未覆盖事件，盘中变化不能确认为收盘信号，缺项不可充作零。")


def session_start(local):
    from mcp_server.p0_preview import market_state
    state = market_state(local,True)["market_state"]
    _require(local.weekday()<5 and state in ("continuous_am","continuous_pm"))
    h,m = (9,30) if state=="continuous_am" else (13,0)
    return local.replace(hour=h,minute=m,second=0,microsecond=0).timestamp()


def velocity(ts,series):
    mid = min(range(1,len(ts)-1),key=lambda i:abs(ts[i]-(ts[0]+ts[-1])/2))
    return (60*(series[mid]-series[0])/(ts[mid]-ts[0]),
            60*(series[-1]-series[mid])/(ts[-1]-ts[mid]))


def flow_state(ts,prices,line,*,window=False):
    if len(ts)<3 or None in line:
        return None
    early,late = velocity(ts,line)
    dp,dn = prices[-1]-prices[0],line[-1]-line[0]
    direction = ("crossed_positive" if line[0]<=0<line[-1] else
                 "outflow_narrowed" if line[0]<line[-1]<0 else
                 "inflow_growing" if line[-1]>line[0]>0 else
                 "crossed_negative" if line[0]>=0>line[-1] else
                 "inflow_fading" if 0<line[-1]<line[0] else
                 "outflow_growing" if line[-1]<line[0]<0 else "flat_or_zero")
    if window:
        # A positive value after the zero origin is not a reversal. Compare
        # successive *rates*, not the arbitrary starting inventory.
        direction = ("crossed_positive" if early<0<late else
                     "crossed_negative" if early>0>late else
                     "outflow_narrowed" if early<late<0 else
                     "outflow_growing" if late<early<0 else
                     "inflow_growing" if late>early>0 else
                     "inflow_fading" if early>late>0 else
                     "steady_in" if early==late>0 else "steady_out" if early==late<0 else "flat_or_zero")
    return dict(state=direction,delta_yi=round(dn,6),early_yi_min=round(early,6),
                late_yi_min=round(late,6),pace_change_yi_min=round(late-early,6),
                price_up_net_down=dp>0>dn,price_down_net_up=dp<0<dn)


def checked_book(value):
    if value is None:
        return None
    _require(type(value) is list and len(value)==4 and all(type(v) is list and len(v)==5 and
             all(finite(x) and x>0 for x in v) for v in value))
    bid,bv,ask,av = value
    _require(bid[0]<ask[0] and all(a>b for a,b in zip(bid,bid[1:]))
             and all(a<b for a,b in zip(ask,ask[1:])))
    return dict(bid=bid,bid_vol=bv,ask=ask,ask_vol=av,spread_bp=round((ask[0]-bid[0])*20000/(ask[0]+bid[0]),2),
                pending_imbalance=round((sum(bv)-sum(av))/(sum(bv)+sum(av)),4))


def candles(ts,prices):
    """Complete wall-clock minute buckets only. Holes split charts, never carry forward."""
    first,last=int(ts[0]//60),int(ts[-1]//60)
    bars = []
    for minute in range(first,last):
        subset = [(t,p) for t,p in zip(ts,prices) if int(t//60)==minute]
        if len(subset)<2 or subset[0][0]-minute*60>35 or (minute+1)*60-subset[-1][0]>35:
            continue
        values = [v for _,v in subset]
        bars.append([minute*60,values[0],max(values),min(values),values[-1],len(values)])
    return bars


def intraday_projection(body,args,local,day):
    from mcp_server.p0_preview import SHANGHAI
    from mcp_server.freshness import tick_evidence
    start = session_start(local)
    data = body["result"]
    ts = data["ts"]
    n = len(ts)
    _require(body["today_open"] is True and data["symbols"]==args["symbols"] and
             type(ts) is list and 1<=n<=64 and all(finite(x) for x in ts)
             and start<=ts[0] and 0<=local.timestamp()-ts[-1]<=30
             and ts[-1]==datetime.fromisoformat(body["generated_at"]).timestamp()
             and all(0<b-a<=75 for a,b in zip(ts,ts[1:]))
             and (n==1 or n>=3 and abs(ts[-1]-ts[0]-args["minutes"]*60)<=20))
    if n==1:
        _require(data.get("flow_paired",0)==0 and not data["sectors"])
    if n>1:
        _require(data.get("flow_method")==FLOW_METHOD and type(data.get("flow_paired")) is int
                 and 0<=data["flow_paired"]<=data["paired"])
    modified = data["modified"]
    if modified is not None:
        t = datetime.fromisoformat(modified)
        _require(t.utcoffset()==local.utcoffset() and t.strftime("%Y%m%d%H%M%S")>=day+"150000"
                 and t.timestamp()<=ts[-1])
    count,valid,k = data["observed"],data["valid"],data["paired"]
    _require(all(type(v) is int for v in (count,valid,k)) and 0<valid and 0<=k<=valid<=count<=10000 and
             len(data["market"])==(n if k else 0) and len(data["rows"])==len(args["symbols"]))
    market = []
    distribution = data["distribution"]
    _require(type(distribution) is list and len(distribution)==len(data["market"]))
    for bin_counts,(up,down,mean,total) in zip(distribution,data["market"]):
        _require(type(bin_counts) is list and len(bin_counts)==7 and
                 all(type(x) is int and 0<=x<=k for x in bin_counts) and sum(bin_counts)==k
                 and sum(bin_counts[:3])==down and sum(bin_counts[4:])==up)
        _require(type(up) is type(down) is int and min(up,down)>=0 and up+down<=k
                 and finite(mean) and finite(total) and total>=0)
        market.append([up,down,round(up*100/k,3),mean,total])
    stocks,allowed = [],set()
    for code,row in zip(args["symbols"],data["rows"]):
        stock = dict(code=code,available=False)
        stocks.append(stock)
        if row is None:
            continue
        vals,book,hints,checks,path,label = row
        q = unpack(QUOTE,vals)
        q["ts"] = q.pop("tick")
        _require(0<=ts[-1]-q["ts"]<=75 and q["ts"]>=start and q["amount_yuan"]>0 and q["vol"]>0
                 and tick_evidence(local,q)["usable"] and type(label) is str
                 and (not label or modified and studies.LABEL.fullmatch(label)))
        allowed.add(label)
        stock.update(available=True,quote=q,book=checked_book(book),reference=unpack(HINTS,hints),
                     checks=states(TRIGGERS,checks),industry=label,window_available=False)
        _require(type(path) is list and (not path or len(path)==n and n>1 and k))
        if path:
            _require(all(type(v) is list and len(v)==3 and finite(v[0]) and v[0]>0 and
                         (v[1] is None or finite(v[1])) and finite(v[2]) and v[2]>=0 for v in path))
            prices,flow,amounts = zip(*path)
            _require(prices[-1]==q["price"] and abs(amounts[-1]-q["amount_yuan"]/1e8)<1e-6
                     and all(b>=a for a,b in zip(amounts,amounts[1:])))
            _require(all(x is None for x in flow) or
                     (data["flow_paired"]>0 and flow[0]==0 and None not in flow and
                      all(abs(b-a)<=y-x+2.1e-8 for a,b,x,y in zip(flow,flow[1:],amounts,amounts[1:]))))
            distance = sum(abs(b-a) for a,b in zip(prices,prices[1:]))
            before,after = velocity(ts,amounts)
            events = []
            for level in ("last_ma20","last_high20"):
                ref=stock["reference"][level]
                if ref is not None:
                    for j,(a,b) in enumerate(zip(prices,prices[1:]),1):
                        if (a>ref)!=(b>ref):
                            events.append([j,level,"above" if b>ref else "at_or_below"])
            events.sort()
            stock.update(window_available=True,path=path,flow=flow_state(ts,prices,flow,window=True),
                         crossing_count=len(events),last_crossings=events[-6:],
                         sampled_minutes=candles(ts,prices),sampled_ohlc=[prices[0],max(prices),min(prices),prices[-1]],
                         path_efficiency=round((prices[-1]-prices[0])/distance,4) if distance else None,
                         turnover_pace_ratio=round(after/before,4) if before>0 else None)
    sectors = []
    flow_count = data.get("flow_paired",0)
    _require(sum(bool(s.get("flow")) for s in stocks)<=flow_count)
    for name,num,base,prices,line,metrics,shape,up in data["sectors"]:
        _require(type(up) is list and len(up)==n and all(type(u) is int and 0<=u<=num for u in up))
        _require(shape in ("na","fade","turn","accel","slow","steady","out"))
        _require(name and name in allowed and type(num) is type(base) is int and 3<=num<=min(k,base)<=10000
                 and type(prices) is type(line) is list and len(prices)==len(line)==n
                 and all(finite(x) for x in prices+line))
        _require(n>1 and line[0]==0 and num<=flow_count)
        flow_count -= num
        allowed.remove(name)
        sectors.append(dict(industry=name,paired=num,mapped=base,mean_pct=prices,active_yi=line,site_shape=shape,
                            up_count=up,up_pct=[round(u*100/num,3) for u in up],
                            flow=flow_state(ts,prices,line,window=True),trajectory=unpack(FLOW_STATS,metrics)))
    heat = []
    for st in stocks:
        if st["available"]:
            q=st["quote"]
            heat.append([st["code"],round(100*(q["price"]/q["prev_close"]-1),4),
                         st["flow"]["delta_yi"] if st.get("flow") else None])
    charts = dict(candles="stocks[].sampled_minutes: epoch_s,O,H,L,C,sample_count，源时间为北京时间，采样近似，禁止补缺",
                  lines="times × industries[].active_yi，按行业，同窗同样本",
                  market_heat_counts=distribution,
                  market_heat_bins_pct=["≤-5","(-5,-2]","(-2,0)","0","(0,2)","[2,5)","≥5"],
                  heat_columns=["code","since_prev_close_pct","window_delta_yi"],heat=heat,
                  breadth="times × market.up_pct，固定样本广度，不能视为完整情绪指数")
    return dict(charts=charts,source="Web L1 sampled + previous v45",data_kind="REAL",live=True,provisional=True,
                trade_date=local.date().isoformat(),generated_at=body["generated_at"],checked_at=local.isoformat(),
                factor_day=day if modified else None,factor_modified=modified,
                minutes=args["minutes"],span_seconds=round(ts[-1]-ts[0],2),
                times=[datetime.fromtimestamp(x,SHANGHAI).strftime("%H:%M:%S") for x in ts],
                market_columns=["up","down","up_pct","equal_pct","amount_yi"],market=market,
                observed=count,current=valid,paired=k,industries=sectors,stocks=stocks,
                flow_method=FLOW_METHOD,flow_paired=data.get("flow_paired",0),
                flow_state_basis="state 比较窗口前后段的估算净额速度，delta_yi 为整窗净额。二者可异号。",
                path_columns=["price","estimated_active_yi","amount_yi"],note=LIVE_NOTE)
