"""Candidate for the existing private REAL channel. No grants at installation."""
from contextlib import contextmanager
from datetime import datetime
import os
from pathlib import Path
import stat
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from mcp_server import batch_output, batch_policy, breadth_only, close_breadth
from mcp_server.p0_preview import SHANGHAI, market_state
from mcp_server.tunnel import archive_check, control as c
from mcp_server.v1 import FACTORS, RULES

SECTORS = frozenset({"research", "concept", "flow"})
LIMIT = batch_policy.EXTENDED | {"market", "latest_check", "rules"}


def permissions():
    # Operator-reviewed transfer scope and independent rollout switches.
    read = batch_policy.read_scopes
    scopes = read(LIMIT, c.STATE/"real-permitted.json") & read(LIMIT, c.STATE/"real-enabled.json")
    if "quotes" not in scopes:
        scopes -= {"etf"}
    if not scopes & {"research", "concept"}:
        scopes -= {"flow"}
    if "close_industry" not in scopes:
        scopes -= {"close_flow"}
    if "screen_count" not in scopes:
        scopes -= {"screen_candidates"}
    if "screen_candidates" not in scopes:
        scopes -= {"screen_changes"}
    return scopes


@contextmanager
def website():
    """Only after approval. No credentials copied, no alternate host, no HTTP replay."""
    from mcp_server.real_access import P0RealAccess
    from mcp_server.ssh_tunnel import ManagedRealAccess
    ref = c.ROOT / "project-root"
    c.private(c.ROOT, True)
    c.private(ref)
    root = Path(ref.read_text(encoding="utf8"))
    env = root / ".env"
    if (not root.is_relative_to(c.HOME) or root.resolve(strict=True) != root
            or root.name != "astock-agent" or env.resolve(strict=True) != env):
        raise PermissionError
    # A parent restricted to the owner can protect a legacy project file.
    private_parent = False
    for path in env.parents:
        info = path.lstat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise PermissionError
        private_parent |= (info.st_mode & 0o077) == 0
        if path == c.HOME:
            break
    info = env.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
            or info.st_mode & 0o022 or (not private_parent and info.st_mode & 0o077)):
        raise PermissionError
    link = ManagedRealAccess()
    try:
        link._ensure()
        yield P0RealAccess(port=link._port, env_file=env)
    finally:
        link.close()


class _Server(MCPServer):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.input_schema["additionalProperties"] = False
        return tools

    async def call_tool(self, name, arguments, context=None):
        arg = {"get_batch_quotes": "codes", "screen_cached_stocks": "keys",
               "get_stock_technical": "code"}.get(name)
        extra = {"screen_cached_stocks":{"candidates", "changes"}, "get_stock_technical":{"bars","indicators"},
                 "get_sector_rankings":{"weakest","last_close"}, "get_market_overview":{"last_close"}}.get(name,set())
        if (name not in self.exposed or type(arguments) is not dict
                or set(arguments) - extra != ({arg} if arg else set())
                or any(type(arguments[k]) is not bool for k in extra & arguments.keys())):
            raise ToolError("工具或参数未开放")
        if arg == "code":
            if type(arguments[arg]) is not str or len(arguments[arg]) != 9:
                raise ToolError("请指定一只股票")
        elif arg:
            values = arguments[arg]
            if (type(values) is not list or not 1 <= len(values) <= 8
                    or any(type(x) is not str or len(x) > 32 for x in values)
                    or len(values) != len(set(values))
                    or (arg == "keys" and not set(values) <= set(FACTORS))):
                raise ToolError("请检查代码或筛选规则")
        return await super().call_tool(name, arguments, context)


def build(guard):
    initial = permissions()
    server = _Server("astock-real", instructions=(
        "本人询问 A 股时优先使用已开放工具。每次查询须 Mac 本人确认。报告来源、北京时间、"
        "交易日和样本范围。已收盘与盘中分开，缺失不可当作零。不得补数、自动重试或循环扫描。"
        "historical=true 表示最近已完成的历史收盘，不能当作今日行情。archive_verified 只代表"
        "归档一致。available=false 时不得推断涨跌家数或强弱。解释内置筛选条件不代表执行过选股。"
        "仅分析获准返回的字段。主动资金为估算，不能认定机构流向。"))
    server.exposed = {"get_market_overview"}
    readonly = ToolAnnotations(read_only_hint=True)

    def now():
        return datetime.now(SHANGHAI)

    def window():
        stamp = now()
        if stamp.weekday() < 5:
            if (stamp.hour, stamp.minute) >= (15, 2):
                return "archive"
            if market_state(stamp, None)["clock_phase"] in ("continuous_am", "continuous_pm"):
                return "market"
        return None

    def run(tool, purpose, required, read, project, session=None):
        def allowed():
            return (required <= initial & permissions()
                    and (session is None or window() == session))
        with guard.authorized(tool, purpose, allowed):
            with website() as api:
                if not allowed():
                    raise PermissionError
                body = read(api)
            return project(body, now=now())

    @server.tool(annotations=readonly, structured_output=True)
    def get_market_overview(last_close: bool = False) -> dict:
        """查询市场涨跌平家数、上涨占比和净上涨家数。last_close=true 指定最近已完成收盘。仅获核验权限时只返回归档回执。"""
        session = window()
        active = initial & permissions()
        if last_close or ("last_breadth" in active and (session != "market" or "market" not in active)):
            return run("get_market_overview", "breadth", {"last_breadth"}, lambda api: api.last_close(),
                       lambda body, now: batch_output.closed(body, {"last_breadth"}, now))
        if session not in active and "latest_check" in active:
            with guard.authorized("get_market_overview", "latest_check",
                                  lambda: "latest_check" in permissions()):
                receipt = archive_check.collect(latest=True)
                return archive_check.report(receipt, now(), latest=True)
        if session == "archive" and session not in initial & permissions():
            return guard()
        if session is None:
            raise ToolError("当前时段无可用市场统计")
        project = close_breadth.project_close if session == "archive" else breadth_only.project
        return run("get_market_overview", "breadth", {session}, lambda api: api.market(),
                   lambda body, now: batch_output.breadth_metrics(project(body, now=now)), session)

    if "rules" in initial:
        server.exposed.add("describe_screen_rules")

        @server.tool(annotations=readonly, structured_output=True)
        def describe_screen_rules() -> dict:
            """解释网站 v45 内置的六项收盘筛选规则、交集与缺失处理。无命中数或名单。"""
            with guard.authorized("describe_screen_rules", "rules", lambda: "rules" in permissions()):
                return dict(data_kind="RULES", source="astock-agent v45 内置条件", rules=dict(RULES),
                            combination="AND", ma20_up="MA20 高于三个交易日前的 MA20，两个窗口均需完整",
                            ranking="RPS120 降序，同分按代码排序，缺少有效 RPS120 或所选字段时不入选",
                            timing="盘中用上一已收盘日，收盘后须等目标交易日完整缓存",
                            notice="仅规则说明，未执行筛选，不代表实际命中。")

    if initial & {"research", "concept", "close_industry", "close_concept"}:
        server.exposed.add("get_sector_rankings")

        @server.tool(annotations=readonly, structured_output=True)
        def get_sector_rankings(weakest: bool = False, last_close: bool = False) -> dict:
            """行业、概念等权涨幅前五，weakest=true 取最弱五组。last_close=true 指定最近收盘。获准时含资金估算或尾盘变化。"""
            active = initial & permissions()
            scopes = active & SECTORS
            closed = active & batch_policy.CLOSE_SECTORS
            if last_close or (closed and (window() != "market" or not scopes)):
                if not closed:
                    raise ToolError("未开放收盘排名")
                if weakest:
                    closed = (closed - {"close_flow"}) | {"weakest"}
                return run("get_sector_rankings", "sector", closed, lambda api: api.research(closed),
                           lambda body, now: batch_output.closed(body, closed, now))
            if not scopes & {"research", "concept"}:
                raise ToolError("板块范围未开放")
            if weakest:
                scopes = (scopes - {"flow"}) | {"weakest"}
            return run("get_sector_rankings", "sector", scopes, lambda api: api.research(scopes),
                       lambda body, now: batch_output.rankings(body, scopes, now), "market")

    if "quotes" in initial:
        server.exposed.add("get_batch_quotes")

        @server.tool(annotations=readonly, structured_output=True)
        def get_batch_quotes(codes: list[str]) -> dict:
            """盘中 1 至 8 个互异股票代码（如 600519.SH）及获准 ETF，逐条核对时刻和缺失。"""
            try:
                symbols = batch_output.symbols_for(codes, initial & permissions())
            except ValueError:
                raise ToolError("代码或品种超出范围") from None
            required = {"quotes"}
            if any(code in batch_output.ETF_CODES for code in symbols):
                required.add("etf")
            return run("get_batch_quotes", "quotes", required, lambda api: api.quotes(symbols),
                       lambda body, now: batch_output.quotes(body, symbols, now), "market")

    if initial & batch_policy.DAILY:
        server.exposed.add("get_stock_technical")

        @server.tool(annotations=readonly, structured_output=True)
        def get_stock_technical(code: str, bars: bool = False, indicators: bool = True) -> dict:
            """单股最新已收盘未复权日线。indicators 取 MA、MACD、BOLL、KDJ，bars 另取最近十根日K。两项单独授权。"""
            try:
                symbol = batch_output.symbols_for([code], set())[0]
            except ValueError:
                raise ToolError("仅限单只 A 股") from None
            scopes = {key for key, yes in (("daily_bars",bars), ("daily_indicators",indicators)) if yes}
            if not scopes:
                raise ToolError("须选择日线或指标")
            purpose = "daily_both" if len(scopes) == 2 else next(iter(scopes))
            return run("get_stock_technical", purpose, scopes, lambda api: api.technical(symbol,scopes),
                       lambda body, now: batch_output.daily(body, symbol, scopes, now))

    if "screen_count" in initial:
        server.exposed.add("screen_cached_stocks")

        @server.tool(annotations=readonly, structured_output=True)
        def screen_cached_stocks(keys: list[Literal["rps120_ge70", "rps50_ge70", "ma20_up",
                                                    "above_ma20", "ma_bull_full", "sector_strong"]],
                                 candidates: bool = False, changes: bool = False) -> dict:
            """按给定条件的交集执行 v45 筛选。默认只计数。获准后 candidates=true 取前五，另加 changes=true 比较盘中价与前收盘 MA20。"""
            if not 1 <= len(keys) <= len(FACTORS) or len(set(keys)) != len(keys) or not set(keys) <= set(FACTORS):
                raise ToolError("请选择互异的已开放因子")
            if changes and not candidates:
                raise ToolError("盘中观察须明确选择候选")
            if candidates:
                required = {"screen_count", "screen_candidates"}
                if changes:
                    required.add("screen_changes")
                return run("screen_cached_stocks", "changes" if changes else "candidates", required,
                           lambda api: api.screen(mode="factor", keys=keys, view="candidates",
                                                  limit=5, changes=changes),
                           lambda body, now: batch_output.candidates(body, keys, now, changes))
            return run("screen_cached_stocks", "count", {"screen_count"},
                       lambda api: api.screen(mode="factor", keys=keys, view="count", limit=1, changes=False),
                       batch_output.count)
    return server
