"""Shared, closed grammar for research. No file paths or credentials in arguments."""
import base64
from datetime import datetime
import hashlib
import json
import math
import re

from mcp_server.v2_request import SOURCE, _require

PATH = "/api/mcp/v3/research"
HEADER = "X-AStock-Research"
WINDOWS = (1, 3, 5, 10, 20, 60)
MAPS = ("ths_concept_members","concept_members_wide","ths_concept_members_wide")
REFERENCES = {"510300.SH": "000300.SH", "159915.SZ": "399006.SZ", "588000.SH": "000688.SH"}
TOOLS = {"research_sectors": ("industry", "concept"), "research_market_history": ("market",),
         "research_price_history": ("stock", "index", "etf")}
GRANTS = {
    "industry": {"v31_industry", "close_industry", "close_flow"},
    "concept": {"v31_concept", "ctx_themes", "last_breadth"},
    "market": {"v31_market", "v2_volume", "last_breadth"},
    "stock": {"v32_stock", "daily_bars", "daily_indicators", "v2_periods"},
    "index": {"v32_index", "ctx_indices", "last_breadth"},
}
GRANTS["etf"] = GRANTS["index"] | {"v32_etf", "etf", "quotes"}
MAINLINE = {"v31_mainline","ctx_themes","screen_count","screen_candidates"}
BASKET = {"v34_etf_basket"}
SCOPES = frozenset({"v31_mainline",*BASKET}) | frozenset(s for group in GRANTS.values() for s in group if s.startswith(("v31_", "v32_")))
DEFAULTS = {
    "research_sectors": dict(names=[], window=5, direction="in", limit=5),
    "research_market_history": dict(bucket="",with_mainline=False),
    "research_price_history": dict(period="all", count=12, cursor=""),
}
LABEL = re.compile(r"[\w ·+&（）()\-./%、↑↓=ⅡⅢⅣⅤⅥ]{1,40}")
COLUMNS = {
    "sectors": "name rank sample approx_net_1d_yi net_3d_yi net_5d_yi net_10d_yi net_20d_yi net_60d_yi "
               "days_valid positive_days positive_streak peak_yi surrendered_yi retained_pct "
               "last5_minus_prior5_yi pen_or_z_delta ret5_pct divergence above_ma5_pct above_ma20_pct above_ma60_pct "
               "month week index_ret5_pct index_ret20_pct rank_jump",
    "trend_clock": "partial_month",
    "events": "name frame event",
    "path": "name date net_yi return_pct",
    "windows": "days eligible positive negative flat",
    "sentiment_sample": "sessions all_ma5_valid fully_layered",
    "leaders": "name score limit_count max_streak tiers net_yi pct example opened merged ranked distinct",
    "rebuilt": "date",
    "map_sample": "rows excluded",
    "strength": "name pen5_pct relative_z smoothed_z",
    "members": "name mapped matched valid5 ma5_pct valid20 ma20_pct valid60 ma60_pct",
    "member_sources": "name mapping reported_count",
    "styles": "name sectors net1_yi net5_yi rank1 rank5 rotation",
    "curve": "bucket total_yi mean_yi days change_pct",
    "sentiment": "date above_ma5_pct micro_pct mid_pct large_pct limit_up limit_down amount_wanyi",
    "themes": "name occurrences example",
    "bars": "symbol frame date open high low close volume_lots ma5 ma10 ma20 ma60 ma120 ma250 "
            "dif dea macd mid upper lower k d j rps50 rps120",
    "periods": "symbol frame bars end close ma20 distance_pct partial_excluded",
    "levels": "symbol side low high distance_pct methods",
    "cycle": "symbol end months position_pct phase",
    "fund": "symbol reference nav shares net_creation",
    "returns": "symbol first sessions pct1 pct5 pct20",
}
TABLES = {k: set(v.split()) for k, v in {
    "industry": "sectors events trend_clock path windows strength styles rebuilt", "concept": "sectors events trend_clock path windows strength members member_sources map_sample",
    "market": "curve sentiment sentiment_sample themes leaders map_sample", "stock": "bars periods levels cycle returns",
    "index": "bars periods levels cycle returns", "etf": "bars periods levels cycle returns fund",
}.items()}
MISSING = {"history", "trend", "breadth", "daily_returns", "selected", "ranking", "sentiment",
           "themes", "curve", "benchmark", "rps", "cycle", "levels", "fund_daily", "fund_nav",
           "fund_shares", "net_creation", "weights", "constituents", "warmup", "incomplete_week",
           "live", "mainline", "adjustment", "membership", "closed_prices", "styles"}
NOTES = {
    "industry": "申万二级诊断归档，行业大单及超大单净额，亿元。近似日序列逐日舍入。强度变化为渗透率差。ret5 为成分中位涨幅复合，均线广度非参涨率。风格按同源完整五日组重排。rebuilt 为缺诊断档时按申万时点成分与大单缓存重算日期。",
    "concept": "同花顺概念净额及日涨幅。成员可重叠，不相加，不与行业大单混排。强度变化为横截面标准分差。members 是同周去重映射与同日同价 v45 的均线广度，非上涨率。member_sources 给出周映射来源与当日披露家数，按各均线有效分母说明缺口。家数相等也不能证明成分完全相同。map_sample 为已扫描原行数与格式排除数。",
    "market": "沪深分时累计成交额为亿元，按相同三分钟桶比较前五日，至少三日。桶为采样区间起点，按实际桶标注，覆盖率仅对应已记录桶或指定桶。缺桶不插值，末桶不代表全天。情绪表成交额为万亿元，MA5上方占比为%，分层市值日可能滞后。涨跌停家数为涨幅阈值估算。themes 仅为题材频次。leaders 按匹配周成分在有效样本内用网站梯队45%、资金35%、涨幅20%评分去重，最高连板同档按大单净额，属启发式。",
    "stock": "锚定收盘日前复权，价为元，量为原始手。RPS50/120 只在对应日线有 v45 同价截面时返回，非周月 RPS。",
    "index": "指数原值，单位点。指数未计算股票横截面 RPS。",
    "etf": "bars、returns、levels 和周期均属于对应指数，单位点。基金份额、净申赎和净值缺失不可用指数替代。盘中基金本身价格另外按已批准批量行情查询。",
}


def required(args):
    return (GRANTS[args["kind"]] | (MAINLINE if args.get("with_mainline") else set())
            | (BASKET if args.get("with_basket") else set()))


def visible(name, scopes):
    return [k for k in TOOLS[name] if GRANTS[k] <= scopes]


def normalize(name, raw):
    _require(type(raw) is dict and name in TOOLS)
    args = {**DEFAULTS[name], **raw}
    if name=="research_market_history":
        args.setdefault("kind","market")
    kind = args.get("kind")
    _require(type(kind) is str and kind in TOOLS[name])
    keys = set(DEFAULTS[name]) | {"kind"}
    if kind in ("industry", "concept"):
        names = args["names"]
        _require(type(names) is list and len(names) <= 8
                 and all(type(n) is str and LABEL.fullmatch(n) and n.strip() == n and ".." not in n and "/" not in n for n in names)
                 and len(names) == len(set(names)) and type(args["window"]) is int
                 and args["window"] in WINDOWS and args["direction"] in ("in", "out")
                 and type(args["limit"]) is int and 1 <= args["limit"] <= 8)
    elif kind == "market":
        _require(type(args["with_mainline"]) is bool)
        b = args["bucket"]
        _require(type(b) is str and (not b or bucket_ok(b)))
    else:
        if "with_basket" in args:
            # Keep the exact original request encoding for legacy clients.
            _require(type(args["with_basket"]) is bool)
            if args["with_basket"]:
                _require(kind=="etf" and not args["cursor"])
                keys.add("with_basket")
            else:
                args.pop("with_basket")
        keys.add("code")
        code = args.get("code")
        _require(type(code) is str and args["period"] in ("all", "D", "W", "M")
                 and type(args["count"]) is int and 1 <= args["count"] <= (40 if args["period"]=="all" else 120)
                 and type(args["cursor"]) is str and (not args["cursor"] or
                 args["period"] != "all" and re.fullmatch(r"[a-f0-9]{24}\.[1-9][0-9]{0,3}", args["cursor"])))
        if kind == "stock":
            _require(re.fullmatch(r"(?:(?:600|601|603|605|688|689)[0-9]{3}\.SH|(?:000|001|002|003|300|301)[0-9]{3}\.SZ|(?:4[0-9]{5}|8[0-9]{5}|920[0-9]{3})\.BJ)", code))
        else:
            _require(code in (REFERENCES if kind == "etf" else REFERENCES.values()))
    _require(set(args) == keys)
    return args


def bucket_ok(value):
    return (re.fullmatch("[0-9]{4}", value) and int(value[2:]) < 60 and int(value[2:]) % 3 == 0
            and ("0930" <= value <= "1130" or "1300" <= value <= "1500"))


def encode(args):
    name = next((n for n, values in TOOLS.items() if args.get("kind") in values), None)
    _require(normalize(name, args) == args)
    wire = base64.urlsafe_b64encode(json.dumps(args, sort_keys=True, ensure_ascii=False,
                                              separators=(",", ":")).encode()).decode()
    _require(len(wire) <= 2048)
    return wire


def decode(value):
    _require(0 < len(value) <= 2048)
    args = json.loads(base64.b64decode(value, altchars=b"-_", validate=True).decode())
    _require(type(args) is dict and encode(args) == value)
    return args


def identifier(args, day):
    return hashlib.sha256((encode(args)+day).encode()).hexdigest()[:24]


def row_ok(key, row, day, symbol):
    keys = COLUMNS[key].split()
    _require(type(row) is list and len(row)==len(keys))
    for col, x in zip(keys, row):
        if col == "symbol":
            _require(x == symbol)
        elif col == "mapping":
            _require(x in MAPS)
        elif col == "reported_count":
            _require(x is None or type(x) is int and 0<x<=10000)
        elif col in ("date", "end", "first"):
            _require(type(x) is str and re.fullmatch("[0-9]{8}", x) and x <= day
                     and datetime.strptime(x, "%Y%m%d").weekday() < 5)
        elif col == "frame" and key != "events":
            _require(x in ("D", "W", "M"))
        elif col == "bucket":
            _require(type(x) is str and bucket_ok(x))
        elif col in ("partial_excluded","partial_month"):
            _require(type(x) is bool)
        elif col in ("name","month","week","event","frame","methods","side","phase","example",
                     "rotation","reference","divergence"):
            _require((x is None and col not in ("name","side")) or type(x) is str and LABEL.fullmatch(x))
        else:
            _require(x is None or type(x) in (int,float) and math.isfinite(x) and abs(x)<1e14)
    if key=="bars":
        o,h,lo,c,v = row[3:8]
        _require(0 < lo <= min(o,c) <= max(o,c) <= h and v >= 0
                 and all(x is None or 0<=x<=100 for x in row[-2:]))
    if key=="sectors":
        _require(all(x is None or 0<=x<=100 for x in row[19:22]))
    if key=="sentiment":
        _require(all(x is None or 0<=x<=100 for x in row[1:5]))


def basket_projection(history,day,now):
    """No imputation. Compute trailing aggregates only over complete, linked sessions."""
    from mcp_server.p0_preview import SHANGHAI
    _require(type(history) is list and len(history) in (0,20))
    previous = None
    valid = 0
    for row in history:
        _require(type(row) is dict and row.keys() in (
            {"label_day","expected_as_of","delta_yi","gap"},
            {"label_day","expected_as_of","delta_yi","gap","ingested_at"}))
        label,actual,value = row["label_day"],row["expected_as_of"],row["delta_yi"]
        for d in (label,actual):
            _require(type(d) is str and re.fullmatch("[0-9]{8}",d)
                     and datetime.strptime(d,"%Y%m%d").weekday()<5)
        _require(actual<label<=day and (not previous or actual==previous))
        previous=label
        if row["gap"] is not None:
            _require(row["gap"] in ("missing","stale","unverified","calendar_lag_conflict") and value is None
                     and "ingested_at" not in row)
            continue
        at=datetime.fromisoformat(row["ingested_at"])
        _require(at.utcoffset()==now.astimezone(SHANGHAI).utcoffset() and at<=now
                 and at.strftime("%Y%m%d")>=actual and row["ingested_at"]==at.isoformat()
                 and type(value) in (int,float) and math.isfinite(value) and abs(value)<1e10)
        valid+=1
    _require(not history or previous==day)
    totals = {}
    for length in (1,5,20):
        values=[r["delta_yi"] for r in history[-length:] if not r["gap"]]
        totals[str(length)]=dict(valid=len(values),expected=length,
                delta_yi=round(math.fsum(values),6) if len(values)==length else None)
    return dict(source="TuShare fund_share / macro_daily",unit="亿份",scope="宽基ETF篮子",
                available=bool(history and history[-1]["gap"] is None),history=history,
                coverage=valid/20,windows=totals,
                note="按标签日前一交易日的份额变化，沿用值不参与汇总。calendar_lag_conflict 表示跨休市后来源日吻合但上游标记沿用，数值留空。篮子不能归因到单只基金，不能换算为净申购金额。")


def project(body, args, now):
    from mcp_server.batch_output import _checked_day
    from mcp_server.p0_preview import market_state, SHANGHAI
    from mcp_server.freshness import observation
    day = _checked_day(body, now).strftime("%Y%m%d")
    k = args["kind"]
    t = datetime.fromisoformat(body["generated_at"])
    _require(body["kind"]=="research" and body["data_kind"]=="REAL" and body["live"] is False
             and body["source"]==SOURCE and body["actual_day"]==day and body["required"]==sorted(required(args))
             and t.utcoffset()==now.astimezone(SHANGHAI).utcoffset()
             and t.strftime("%Y%m%d%H%M%S")>=day+("093000" if k=="market" else "150000")
             and t<=datetime.fromisoformat(body["query_time"])
             and observation("screen", now=now, required_day=day, actual_day=day)["usable"])
    data = body["result"]
    _require(data["id"]==identifier(args, day) and type(data["tables"]) is dict
             and data["tables"].keys()<=TABLES[k] and type(data["missing"]) is list
             and set(data["missing"])<=MISSING)
    symbol = REFERENCES.get(args.get("code"), args.get("code")) if k=="etf" else args.get("code")
    tables = {}
    for key, rows in data["tables"].items():
        _require(type(rows) is list and len(rows)<=dict(path=480, bars=120, sectors=8, leaders=5, members=8, rebuilt=60, curve=82,
                                                       sentiment=60, themes=6).get(key, 48))
        for row in rows:
            row_ok(key, row, day, args.get("code") if key=="fund" else symbol)
        tables[key] = dict(columns=COLUMNS[key].split(), rows=rows)
    if k=="market" and not args["with_mainline"]:
        _require(not data["tables"].keys() & {"leaders","map_sample"})
    stamps = data.get("file_times",{})
    _require(type(stamps) is dict and stamps.keys() <= {
        "tushare_daily","tushare_adj_factor","factor_table","tushare_index_range","tushare_stock_daily",
        "tushare_stock_adj","sector_diagnosis","sector_mtf","tushare_sw_member_hist","tushare_moneyflow",
        "tushare_limit_U",*MAPS,"ths_concept_flow","sentiment","market_vol_curve"})
    for folder,stamp in stamps.items():
        parsed = datetime.fromisoformat(stamp)
        _require(parsed.utcoffset()==t.utcoffset() and parsed<=t)
        if folder in MAPS:
            _require(k=="concept" or k=="market" and args["with_mainline"])
            close = datetime.strptime(day,"%Y%m%d").replace(hour=15,tzinfo=t.tzinfo)
            _require(parsed<=close and parsed.isocalendar()[:2]==close.isocalendar()[:2])
    if k=="market":
        buckets=[r[0] for r in data["tables"].get("curve",[])]
        _require(buckets==sorted(set(buckets)) and (not args["bucket"] or set(buckets)<={args["bucket"]}))
        if t.strftime("%Y%m%d%H%M%S")<day+"150000":
            # A curve is written intraday. It can be used alone after the close,
            # never to authorize an early sentiment, theme or closing leader table.
            _require(buckets and t.strftime("%H%M")>=buckets[-1] and "market_vol_curve" in stamps
                     and datetime.fromisoformat(stamps["market_vol_curve"])==t
                     and not any(rows for key,rows in data["tables"].items() if key!="curve"))
        for r in data["tables"].get("curve",[]):
            _require(r[1]>0 and type(r[3]) is int and 0<=r[3]<=5 and
                     (r[2] is None and r[4] is None if r[3]<3 else r[2]>0 and r[4] is not None))
        ds=[r[0] for r in data["tables"].get("sentiment",[])]
        _require(not ds or ds==sorted(set(ds)) and ds[-1]==day)
    selected = [r[0] for r in data["tables"].get("sectors", [])]
    _require(len(selected)==len(set(selected)) and (not args.get("names") or set(selected)<=set(args["names"])))
    for key in ("path", "events", "members", "member_sources", "strength"):
        _require(all(r[0] in selected for r in data["tables"].get(key, [])))
    if k=="concept":
        sources = data["tables"].get("member_sources",[])
        members = data["tables"].get("members",[])
        _require(len({r[0] for r in members})==len(members) and
                 [r[0] for r in sources]==[r[0] for r in members] and all(r[1] in stamps for r in sources))
        for row in members:
            _require(type(row[1]) is int and type(row[2]) is int and 0<=row[2]<=row[1]<=450000)
            for j in (3,5,7):
                _require(type(row[j]) is int and 0<=row[j]<=row[2] and
                         (row[j+1] is None if not row[j] else row[j+1] is not None and 0<=row[j+1]<=100))
    if k in ("industry","concept"):
        _require(args["names"] or len(selected)<=args["limit"])
        for row in data["tables"].get("sectors",[]):
            name = row[0]
            path = [r[2] for r in data["tables"].get("path",[]) if r[0]==name]
            for days,amount in zip(WINDOWS,row[3:9]):
                window = path[-days:]
                if None in window:
                    _require(amount is None)
                else:
                    _require(amount is not None and abs(math.fsum(window)-amount)<=0.00001)
            _require(row[9]==sum(x is not None for x in path[-args["window"]:]))
            ds=[r[1] for r in data["tables"].get("path",[]) if r[0]==name]
            _require(len(ds)==60 and ds==sorted(set(ds)) and ds[-1]==day)
        for n,eligible,positive,negative,flat in data["tables"].get("windows",[]):
            _require(n in WINDOWS and eligible==positive+negative+flat and
                     all(type(x) is int and 0<=x<=data["total"] for x in (eligible,positive,negative,flat)))
    bars = data["tables"].get("bars", [])
    for freq in ("D","W","M"):
        dates = [r[2] for r in bars if r[1]==freq]
        _require(dates==sorted(set(dates)) and len(dates)<=args.get("count",0)
                 and (not dates or args["period"] in ("all", freq)))
        if freq=="D" and dates and not args["cursor"]:
            _require(dates[-1]==day)
    if k in ("index","etf","stock"):
        _require(len(data["tables"].get("returns",[]))==1 and
                 any(r[1]=="D" and r[3]==day for r in data["tables"].get("periods",[])))
        _require(all(r[-2:]==[None,None] for r in bars if k!="stock" or r[1]!="D"))
    _require(("basket" in data)==bool(args.get("with_basket")))
    extra = {}
    if args.get("with_basket"):
        _require(k=="etf" and not args["cursor"])
        extra["broad_etf_basket"]=basket_projection(data["basket"],day,now)
    if k=="etf":
        _require(data["tables"].get("fund")==[[args["code"],symbol,None,None,None]])
    cursor = data.get("next","")
    _require(type(cursor) is str)
    _require(not cursor or re.fullmatch(r"[a-f0-9]{24}\.[1-9][0-9]{0,3}",cursor) and args["period"]!="all")
    n, total = data["covered"], data["total"]
    _require(type(n) is int and type(total) is int and 0<=n<=total<=10000)
    notes = NOTES[k]
    if k in ("industry","concept"):
        notes += (" 仅闭市统计。走势为期末入选组，排名按完整目标窗口。留存=期末累计净额/窗口正峰值，"
                  "回吐=峰值减期末，不可认定兑现或资金去向。板块指数周线可能未闭合，月线以 trend_clock 为准，缺标记时不推定闭合。")
    elif k!="market":
        notes += (" 仅闭合周月，首个可能残缺周期剔除。均线与递推指标从本次可核历史起算，"
                  "预热不足为 null。关键带和窗口阶段为启发式，不能作历史回测信号。")
    return dict(data_kind="REAL", live=False, source=data_source(k), trade_date=body["trade_date"],
                generated_at=t.isoformat(), source_max_file_mtime=stamps, checked_at=now.isoformat(),
                market_state=market_state(now,body["today_open"])["market_state"],
                selection=args, available=any(r for key,r in data["tables"].items() if key not in ("fund","windows","map_sample","rebuilt","trend_clock")),
                sample=n, expected=total, coverage=round(n/total,5) if total else None,
                coverage_basis=("完整排名窗口的板块数/当前诊断样本" if k in ("industry","concept") else
                                "目标交易桶中有至少三天基准的桶数/目标日有效桶" if k=="market" else
                                "连续有效日线/可核交易日"), missing=data["missing"], tables=tables,
                next_cursor=cursor, **extra, note=notes+" 更新时间为本次核对缓存的文件修改时间，不代表交易发生或数据公布时刻。")


def data_source(k):
    return {"industry":"sector_diagnosis L2 + sector_mtf + style_radar",
            "concept":"ths_concept_flow + sector_diagnosis + sector_mtf",
            "market":"market_vol_curve + sentiment / KPL",
            "stock":"TuShare daily + adj_factor + v45",
            "index":"TuShare index_daily / index_board",
            "etf":"ETF reference only / index_board"}[k]
