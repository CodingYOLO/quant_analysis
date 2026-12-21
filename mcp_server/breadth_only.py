"""Isolated, opt-in ChatGPT breadth candidate. No implicit data source or fallback."""
from __future__ import annotations

from datetime import datetime, timezone
import math
import threading
import time

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from mcp_server.p0_preview import SHANGHAI, market_state
from mcp_server.v1 import ENABLED, check_breadth, validate


class _BreadthServer(MCPServer):
    """Reject unknown arguments before the SDK can silently discard them."""

    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.input_schema["additionalProperties"] = False
        return tools

    async def call_tool(self, name, arguments, context=None):
        if name != "get_market_overview" or arguments != {}:
            raise ToolError("Only get_market_overview with no arguments is available")
        return await super().call_tool(name, arguments, context)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def project(body, *, now: datetime, mock: bool = False):
    """Emit only generated labels and checked aggregate fields for this channel."""
    check_breadth(body)
    status, coverage = body["status"], body["coverage"]
    kind = "MOCK" if mock else "REAL"
    source = "MOCK memory" if mock else "Web Mushuju L1 only"
    if (body["data_kind"] != kind or status.get("data_kind") != kind
            or body.get("source") != source or now.utcoffset() is None):
        raise ValueError("Invalid source or time")
    local = now.astimezone(SHANGHAI)
    day = local.date().isoformat()
    trade = status.get("trade_day_confirmed")
    if trade is not None and type(trade) is not bool:
        raise ValueError("Invalid calendar")
    phase = market_state(local, trade)["market_state"]
    output = dict(data_kind=kind, source=source, available=False, live=False,
                  checked_at=local.isoformat(timespec="seconds"), market_state=phase,
                  unit="stocks", scope="A-share sample in Web memory, not a listing census")
    if phase == "after_close" and status.get("market_state") == phase and body.get("trade_date") == day:
        return dict(output, trade_date=day, reason="已收盘，未取得已验证的收盘归档。不可用实时统计。")
    if trade is not True or phase not in ("continuous_am", "continuous_pm"):
        return dict(output, reason="Trading day unconfirmed or outside continuous trading")
    if (body.get("trade_date") != day or status.get("market_state") != phase
            or status.get("clock_phase") != phase):
        return dict(output, reason="Date or trading session mismatch")
    if (body.get("available") is not True or not coverage["included"]
            or body.get("live") is not True or status.get("feed_running") is not True
            or status.get("source") != "全推" or status.get("freshness") != "live"
            or body.get("timeliness") != "live" or body.get("provisional") is not True):
        return dict(output, reason="No usable live full-push sample")
    oldest, latest = coverage.get("oldest_epoch"), coverage.get("latest_epoch")
    sampled = body.get("sample_at_epoch")
    stamp = datetime.fromisoformat(status["fullpush_updated_at_utc"])
    if stamp.tzinfo is None:
        raise ValueError("Missing source timezone")
    epoch = now.timestamp()
    if (not all(_number(v) for v in (oldest, latest, sampled))
            or not epoch - 300 <= oldest <= latest <= sampled <= epoch
            or epoch - latest > 15 or not 0 <= epoch - stamp.timestamp() <= 15
            or coverage.get("max_age_seconds") != 300
            or market_state(datetime.fromtimestamp(sampled, SHANGHAI), trade)["market_state"] != phase):
        return dict(output, reason="Stale, future or inconsistent sample time")
    n, total = coverage["included"], coverage["snapshot_a_shares"]
    missing = coverage.get("volume_unknown")
    excluded = [coverage.get(k) for k in ("excluded_merged", "excluded_invalid_or_stale",
                                         "excluded_halted_or_no_trade")]
    if (any(type(i) is not int or i < 0 for i in [missing, *excluded])
            or missing > n or sum(excluded) != total - n):
        raise ValueError("Invalid coverage")
    stats = body["overview"]["breadth"]
    return dict(output, available=True, live=True, provisional=True, trade_date=day,
                sample_at_epoch=sampled, newest_epoch=latest, oldest_epoch=oldest,
                up=stats["up"], down=stats["down"], flat=stats["flat"],
                up_ratio=round(stats["up"]/n, 6), included=n, snapshot_a_shares=total,
                coverage_ratio=round(n/total, 6), volume_unknown=missing,
                partial=(total != n or missing > 0))


def build_breadth_server(access, *, features=ENABLED, mock=False, clock=None, allow_close=False):
    """Separate from build_real_server, which also registers snapshot and catalog."""
    if validate(features) != {"market"}:
        raise ValueError("Only the separately approved market scope is allowed")
    if clock is not None and not mock:
        raise ValueError("Test clock requires MOCK")
    server = _BreadthServer("astock-breadth-mock" if mock else "astock-breadth",
                       instructions="Read-only A-share sample breadth. State data kind, source, time, "
                       "provisional nature and coverage. Ratios use 0–1. State unknown volume. "
                       "Never infer full-market totals or fill missing results. No individual quotes. "
                       "For a replay, report trade_date, as_of, 已收盘 and 网站归档样本. "
                       "Never present it as live or official. Do not combine with a live sample.")
    lock = threading.Lock()
    last = -math.inf

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def get_market_overview() -> dict:
        """Read sample breadth. Clearly distinguish verified live data and approved close replay."""
        nonlocal last
        if not lock.acquire(blocking=False):
            raise ToolError("Breadth request already running")
        try:
            if time.monotonic() - last < 1:
                raise ToolError("Pause before another breadth request")
            last = time.monotonic()
            try:
                body = access.market()
                now = clock() if clock else datetime.now(timezone.utc)
                if allow_close is True and "schema" in body:
                    from mcp_server.close_breadth import project_close
                    return project_close(body, now=now, mock=mock)
                return project(body, now=now, mock=mock)
            except Exception:
                # Never pass Web, SSH, validation payloads or exception text to a caller.
                raise ToolError("Breadth unavailable or response validation failed") from None
        finally:
            lock.release()

    return server
