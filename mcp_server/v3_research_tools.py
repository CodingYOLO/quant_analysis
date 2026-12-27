"""Register identical, explicitly granted research tools on both resident channels."""
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp_server import v3_research_contract as wire


def checked(name, raw, active):
    try:
        args = wire.normalize(name,raw)
        if not wire.required(args) <= active:
            raise ValueError
        return args
    except (ValueError,TypeError,KeyError):
        raise ToolError("未开放该研究范围或参数无效。不要更换范围或自动重试。") from None


def describe(tool, scopes):
    props = tool.input_schema["properties"]
    props["kind"]["enum"] = wire.visible(tool.name,scopes)
    if not wire.MAINLINE <= scopes:
        props.pop("with_mainline",None)
    if "names" in props:
        props["names"].update(maxItems=8,uniqueItems=True,description="精确站内名称，不传时按完整窗口排名。")
        props["window"].update(enum=list(wire.WINDOWS))
        props["limit"].update(minimum=1,maximum=8)
    if "with_mainline" in props:
        props["with_mainline"]["description"] = "同时核对网站涨停梯队的主线与领涨股。"
    if "with_basket" in props:
        if wire.BASKET | wire.GRANTS["etf"] <= scopes:
            props["with_basket"]["description"]="仅 etf 首页可选。附加全站宽基篮子份额变化，同一时点只取一次，不得分摊给单只基金。"
        else:
            props.pop("with_basket")
    if "count" in props:
        props["count"].update(minimum=1,maximum=120,description="每周期根数。all 至多40，指定周期至多120。")


def etf_history_quality(result):
    """Classify only the already validated response. Never fetch a second series."""
    selection = result["selection"]
    ref = wire.REFERENCES[selection["code"]]
    tables = result["tables"]

    def rows(name):
        table = tables.get(name, {})
        return [dict(zip(table["columns"], values)) for values in table.get("rows", [])]

    periods = rows("periods")
    bars = rows("bars")
    frames = {}
    for frame in ("D", "W", "M") if selection["period"] == "all" else (selection["period"],):
        page = [r for r in bars if r["frame"] == frame]
        summary = [r for r in periods if r["frame"] == frame]
        info = dict(requested=selection["count"], returned=len(page), status="missing")
        frames[frame] = info
        if len(summary) != 1 or not page:
            continue
        current = summary[0]
        if (current["symbol"] != ref or any(r["symbol"] != ref for r in page)
                or len(page) > current["bars"] or page[-1]["date"] > current["end"]
                or (not selection["cursor"] and page[-1]["date"] != current["end"])):
            raise ValueError("Inconsistent ETF reference page")
        indicators = ("ma5","ma10","ma20","ma60","ma120","ma250","dif","dea",
                      "macd","mid","upper","lower","k","d","j")
        info.update(status="page_complete" if len(page)==selection["count"] else "short_page",
                    first=page[0]["date"], last=page[-1]["date"],
                    latest_closed=current["end"], partial_excluded=current["partial_excluded"],
                    available_bars=current["bars"],
                    missing_at_page_end=[key for key in indicators if page[-1][key] is None])
    return dict(reference=ref, basis="reference_index_only", fund_history_available=False,
                reference_sessions=result["sample"], expected_sessions=result["expected"],
                reference_history_gap=("history" in result["missing"] or result["sample"] != result["expected"]),
                periods=frames, note="覆盖率、闭合周期和指标仅对应跟踪指数。满页不代表指标齐备。基金历史、净值及申赎不可由指数或宽基篮子推断。")


def register(server, readonly, run):
    def enabled(name):
        if wire.visible(name, server.initial):
            server.exposed.add(name)
            return True
        return False

    def fetch(name, raw):
        args = checked(name,raw,server.current_scopes())
        def project(body, now):
            result = wire.project(body,args,now)
            if args["kind"] == "etf":
                result["etf_history_quality"] = etf_history_quality(result)
            return result
        return run(name,"research",wire.required(args),
                   lambda api:api._read_web(wire.PATH,selection=args),
                   project)

    if enabled("research_sectors"):
        @server.tool(annotations=readonly,structured_output=True)
        def research_sectors(kind:Literal["industry","concept"], names:list[str]=[], window:int=5,
                             direction:Literal["in","out"]="in", limit:int=5) -> dict:
            """最近完整收盘，行业或概念的1/3/5/10/20/60日净额、持续性、峰值回吐、资金价格背离、周期及事件。可指定板块或按窗口看净额最高/最低。行业有均线广度及风格，概念成分广度须以 members 及分母为准。"""
            return fetch("research_sectors",dict(kind=kind,names=names,window=window,direction=direction,limit=limit))

    if enabled("research_market_history"):
        @server.tool(annotations=readonly,structured_output=True)
        def research_market_history(kind:Literal["market"]="market", bucket:str="", with_mainline:bool=False) -> dict:
            """最近完整交易日的沪深同桶累计成交额与前五日对照、情绪和市值分层MA5广度、热点题材代表。bucket 留空取曲线，或指定三分钟桶如 1030。"""
            return fetch("research_market_history",dict(kind=kind,bucket=bucket,with_mainline=with_mainline))

    if enabled("research_price_history"):
        @server.tool(annotations=readonly,structured_output=True)
        def research_price_history(kind:Literal["stock","index","etf"], code:str,
                                   period:Literal["all","D","W","M"]="all", count:int=12, cursor:str="", with_basket:bool=False) -> dict:
            """收盘前复权个股或指数原值日周月K、MA、MACD、BOLL、KDJ、股票日RPS、支撑压力和阶段。指数限000300.SH/399006.SZ/000688.SH。etf价量只对应三只白名单基金的跟踪指数，基金本身盘中比较用 get_batch_quotes。单周期用next_cursor取更早页。"""
            return fetch("research_price_history",dict(kind=kind,code=code,period=period,count=count,cursor=cursor,with_basket=with_basket))

def register_signals(server, readonly, run):
    from mcp_server import v3_signal_contract as signals

    def get(name,raw):
        args = signals.normalize(name,raw)
        return run(name,"research",signals.required(args),
                   lambda api:api._read_web(signals.PATH,selection=args),
                   lambda body,now:signals.project(body,args,now))

    if signals.CLOSED <= server.initial:
        server.exposed.add("research_candidates")

        @server.tool(annotations=readonly,structured_output=True)
        def research_candidates(symbols:list[str], strategy:str="all", sort_by:str="score",
                                ascending:bool=False, limit:int=10, cursor:str="") -> dict:
            """指定池1至100只股票最近完整收盘多策略会诊，按证据数或因子排序，每页最多20。主升、趋势回踩、突破、共振、暗流、资金背离、筹码与关键位。有补充证据时核对连续资金日数、零值日、前收支撑带和缩量收复。质量分不代替实际触带。缺项不当否决。自定义 v45 条件先用 screen_v45。"""
            return get("research_candidates",dict(symbols=symbols,strategy=strategy,sort_by=sort_by,
                       ascending=ascending,limit=limit,cursor=cursor))

    if signals.LIVE <= server.initial:
        server.exposed.add("research_intraday")

        @server.tool(annotations=readonly,structured_output=True)
        def research_intraday(symbols:list[str], minutes:int=5) -> dict:
            """连续交易时段1至8只完整代码，5/15/30分钟同窗价格、主动资金估算、五档挂单、广度、板块与观察条件。采样不等于标准分钟K，缺窗不推断。"""
            return get("research_intraday",dict(symbols=symbols,minutes=minutes))
