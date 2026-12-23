"""Candidate tools. No grants shipped. Use the existing recipient guard for every read."""
from functools import lru_cache
import json
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import v2_contract as output, v2_request as rules
from mcp_server import context_contract, v3_scenes, v3_pool_contract as pool
from mcp_server.batch_output import symbols_for

TOOLS = {"compare_closed_industries":"rotation", "screen_v45": "scan", "get_closed_turnover": "volume",
         "study_stock_structure": "study", "get_tail_distribution": "tail",
         "get_close_context": "context"}


@lru_cache(maxsize=1)
def dictionary():
    return json.loads(Path(__file__).with_name("v2_fields.json").read_text(encoding="utf8"))


def parts(active):
    return [key for key,scope in rules.STUDIES.items()
            if scope in active and (key!="periods" or "daily_indicators" in active)]


def visible(name, active):
    if name=="get_close_context":
        return bool(context_contract.visible(active))
    if name=="study_stock_structure":
        return bool(parts(active))
    if name=="screen_v45":
        return {"v2_screen","screen_count","screen_candidates"} <= active
    return rules.request(TOOLS[name],{})[0] <= active


def describe(tool, active):
    props=tool.input_schema["properties"]
    kind = TOOLS[tool.name]
    if kind in v3_scenes.OPTIONS:
        key, grants, note = v3_scenes.OPTIONS[kind]
        if grants <= active:
            props[key]["description"] = note
            tool.description += f" {key}=true {note}"
        else:
            props.pop(key, None)
    if tool.name=="get_close_context":
        allowed=context_contract.visible(active)
        props["parts"]["items"]["enum"]=allowed
        props["parts"].update(minItems=1,maxItems=len(allowed),uniqueItems=True)
    if tool.name=="study_stock_structure":
        props["parts"]["items"]["enum"]=parts(active)
        props["parts"].update(minItems=1, maxItems=len(parts(active)), uniqueItems=True)
    if tool.name=="screen_v45":
        if "quotes" not in active:
            props.pop("with_quotes", None)
        else:
            props["with_quotes"]["description"]="仅连续交易时按需取前五候选的一次批量行情，不复算盘中因子。"
            tool.description += " 连续交易时要比较候选当日表现，指定 with_quotes=true，核对原排名、报价时间及缺失。"
        schema=dictionary()
        if pool.GRANTS <= active:
            props["symbols"] = dict(type="array",items=dict(type="string"),minItems=1,maxItems=pool.MAX_POOL,
                description="用户指定的股票池。代码、交易所前后缀或精确简称，不传文件正文。")
            props["fields"].update(maxItems=8,uniqueItems=True,description="附加比较列，使用 filters 的字段名。")
            props["fields"]["items"]["enum"]=list(schema["fields"])
            props["sort_by"].update(enum=["",*schema["fields"]],description="默认预设排序列，无预设默认 rps120。")
            props["limit"].update(minimum=1,maximum=pool.MAX_POOL)
            props["cursor"].update(description="下一页照传 next_cursor 和原有条件，快照变化时重新查询首页。")
            tool.description += (" 指定股票池用 symbols，一次最多100项，不设条件可直接对比。"
                                 "横向诊断按需加 ret20、volume_ratio、pe_ttm、roe 等字段。对照筛选前池中位数和反向证据。"
                                 "股票池支持 fields、sort_by、ascending、limit 和 cursor，不与 with_quotes 合用。"
                                 "逐项说明缺失、落选和排名。仅全市场或行业旧模式返回前五。")
        else:
            for arg in pool.DEFAULTS:
                props.pop(arg,None)
        props["keys"].update(maxItems=16,uniqueItems=True,description="可选条件，取交集。"+
            "、".join(f"{key}={label}" for key,label in schema["keys"].items()))
        props["keys"]["items"]["enum"]=list(schema["keys"])
        props["filters"].update(maxItems=6,description="列名:比较符:数值。比较符为 ge/gt/le/lt/eq。"+
            "、".join(f"{key}={label}" for key,label in schema["fields"].items()))
        props["preset"].update(enum=["",*schema["presets"]],description="按网站预设筛选与排序。"+
            "、".join(f"{key}={spec['label']}" for key,spec in schema["presets"].items()))


def validate(name, raw, active):
    try:
        kind=TOOLS[name]
        if type(raw) is not dict:
            raise ValueError
        if kind in v3_scenes.OPTIONS:
            key, grants, _ = v3_scenes.OPTIONS[kind]
            raw = dict(raw)
            include = raw.pop(key, False)
            if type(include) is not bool or (include and not grants <= active):
                raise ValueError
        if kind=="scan":
            raw = dict(raw)
            with_quotes = raw.pop("with_quotes", False)
            if type(with_quotes) is not bool or (with_quotes and "quotes" not in active):
                raise ValueError
        args=dict({"keys":[],"filters":[],"industry":"","preset":""} if kind=="scan" else {},**raw)
        if kind=="scan" and raw.keys() & pool.DEFAULTS.keys():
            if with_quotes or "symbols" not in raw:
                raise ValueError
            kind,required,path="pool",pool.GRANTS,pool.PATH
            args={**pool.DEFAULTS,**args}
            pool.encode(args)
        else:
            required,path=context_contract.request(kind,args)
        if not required <= active:
            raise ValueError
        if kind=="study":
            symbols_for([args["code"]],set())
        if kind in ("scan","pool"):
            data=dictionary()
            if kind=="pool" and (set(args["fields"])-data["fields"].keys() or
                                 (args["sort_by"] and args["sort_by"] not in data["fields"])):
                raise ValueError
            if (not set(args["keys"])<=data["keys"].keys() or
                    any(v.split(":")[0] not in data["fields"] for v in args["filters"]) or
                    (args["preset"] and args["preset"] not in data["presets"])):
                raise ValueError
        return kind,args,required,path
    except (TypeError,KeyError,ValueError):
        raise ToolError("条件、品种或权限不匹配。不得省略条件重新查询。") from None


def register(server, readonly, run):
    def fetch(name, raw):
        kind,args,scopes,path=validate(name,raw,server.current_scopes())
        if kind=="pool":
            return run(name,"scan",scopes,lambda api:api._read_web(path,selection=args),
                       lambda body,now:pool.project(body,args,now,dictionary()))

        def checked(body,now):
            result=output.project(body,kind,args,now)
            if kind=="scan":
                meta=dictionary()["presets"].get(args["preset"])
                expected=meta if meta else dict(keys=args["keys"],order="rps120")
                if any(result[k]!=expected[k] for k in ("keys","order")):
                    raise ValueError("Screener definition changed")
            return result

        if kind == "scan" and raw.get("with_quotes"):
            return run(name,kind,scopes | {"quotes"},lambda api:api._read_web(path),checked,
                       session="market", candidate_quotes=True)
        if kind in v3_scenes.OPTIONS:
            key, grants, _ = v3_scenes.OPTIONS[kind]
            if raw.get(key):
                return run(name,kind,scopes | grants,lambda api:api._read_web(path),checked,
                           scene=(kind,args))
        return run(name,kind,scopes,lambda api:api._read_web(path),checked)

    def enabled(name):
        if visible(name,server.initial):
            server.exposed.add(name)
            return True
        return False

    if enabled("get_close_context"):
        @server.tool(annotations=readonly,structured_output=True)
        def get_close_context(parts:list[Literal["indices","themes","valuation","seats","quality"]],
                              with_breadth:bool=False) -> dict:
            """按需一次取最近完整收盘的指数强弱 indices、五日概念资金与涨幅 themes、市场估值 valuation、龙虎榜机构席位方向 seats、股东户数与扣非增长交集 quality。仅可选已启用项。"""
            return fetch("get_close_context",dict(parts=parts,with_breadth=with_breadth))

    if enabled("compare_closed_industries"):
        @server.tool(annotations=readonly,structured_output=True)
        def compare_closed_industries() -> dict:
            """最近两个相邻完整交易日，比较行业等权涨幅前五进出、同名行业排名和参涨率变化。不推断盘中连续轮动或资金去向。"""
            return fetch("compare_closed_industries",{})

    if enabled("get_tail_distribution"):
        @server.tool(annotations=readonly,structured_output=True)
        def get_tail_distribution(with_leaders:bool=False) -> dict:
            """最近完整收盘所有有效配对行业。改善后仍负、归零、负转正等计数及最多一个真实反例。两帧不能证明连续轮动。"""
            return fetch("get_tail_distribution",dict(with_leaders=with_leaders))

    if enabled("get_closed_turnover"):
        @server.tool(annotations=readonly,structured_output=True)
        def get_closed_turnover() -> dict:
            """沪深两市股票收盘成交额，对比上一交易日及此前五日均值。剔除北交所，不能当作盘中总额。"""
            return fetch("get_closed_turnover",{})

    if enabled("study_stock_structure"):
        @server.tool(annotations=readonly,structured_output=True)
        def study_stock_structure(code:str,parts:list[Literal["periods","chips","flows"]],
                                  with_bars:bool=False) -> dict:
            """一只股票，按需指定已开放模块。periods 比较未复权闭合日周月、前20根区间与量比，chips 为筹码成本，flows 为近1/5/20日大单估算。不以样本不足推共振。"""
            return fetch("study_stock_structure",dict(code=code,parts=parts,with_bars=with_bars))

    if enabled("screen_v45"):
        @server.tool(annotations=readonly,structured_output=True)
        def screen_v45(keys:list[str]=[],filters:list[str]=[],industry:str="",preset:str="",
                       with_quotes:bool=False,symbols:list[str]|None=None,fields:list[str]=[],
                       sort_by:str="",ascending:bool=False,limit:int=20,cursor:str="") -> dict:
            """最近闭合 v45，自定义条件如 pe_ttm:gt:0。精确行业名或全市场，按交集给前五、缺失和顺序淘汰人数。preset 与 keys 互斥，均可叠加 filters。不执行或保存私人策略。"""
            args=dict(keys=keys,filters=filters,industry=industry,preset=preset,with_quotes=with_quotes)
            if symbols is not None:
                args.update(symbols=symbols,fields=fields,sort_by=sort_by,ascending=ascending,
                            limit=limit,cursor=cursor)
            return fetch("screen_v45",args)
