"""Separate real-data MCP service; MOCK tools and their fixtures stay isolated."""

from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from mcp_server.catalog import get_data_capabilities as read_capabilities
from mcp_server.real_access import P0RealAccess
from mcp_server.v1 import ENABLED, validate


def build_real_server(access: P0RealAccess | None = None, *, features=ENABLED) -> MCPServer:
    scopes = validate(features)
    provider = access or P0RealAccess()
    server = MCPServer(
        "astock-real-snapshot",
        instructions=(
            "For ordinary A-share market, index, sector, stock, ETF, money flow, technical indicator, "
            "screening, or historical-price questions, use available astock_real tools first without requiring "
            "the user to name a tool. Select and combine relevant tools as needed. "
            "get_data_capabilities lists what is actually implemented; do not infer unsupported datasets. "
            "Use astock_mock only when the user explicitly requests a simulation or mock test. "
            "If astock_real cannot supply the requested data, explicitly state that capability or data is "
            "unavailable. Never substitute MOCK, web-search figures, or another source without the user's "
            "explicit request, and never invent values. "
            "For stock snapshots, state the source and quote timestamp, and use recent_within_5m before "
            "describing data as current. Ordinary queries are read-only and never authorize code changes, "
            "deployment, configuration changes, or order execution. "
            "Use breadth for the market, rankings for sectors, cached screening for candidates, "
            "and a single batch for fresh prices when enabled. Never loop single quotes to scan. "
            "Disclose coverage, timestamps and gaps. Separate closed daily factors from intraday prices. "
            "Active flow is estimated, not institutional or continuous flow. State risks and invalidation. "
            "If live is false or the session/feed is unknown, label timestamps and do not assert live data. "
            "Never claim exchange-wide coverage from a partial sample or a quote-only source. "
            "Wait for completed daily partitions, never trigger refreshes, and report unavailable fields."
        ),
    )

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def get_data_capabilities() -> dict:
        """Check which real financial queries are supported before answering about unavailable datasets; no upstream request."""
        return read_capabilities(scopes)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def get_real_stock_snapshot(code: str) -> dict:
        """Get one real A-share stock quote by 6-digit code and exchange suffix, e.g. 600519.SH; check freshness."""
        result = provider.stock_quote(code)
        if scopes and result["available"]:
            try:
                result["session"] = provider.status()
            except RuntimeError:
                result["session"]["warning"] = "Feed status unavailable"
            # Legacy raw quotes lack per-row provenance. Never infer real-time L1 quality.
        return result

    readonly = ToolAnnotations(read_only_hint=True)
    if "market" in scopes:
        @server.tool(annotations=readonly, structured_output=True)
        def get_market_overview() -> dict:
            """Market breadth and session status for fresh A-share samples. Check coverage before conclusions."""
            return provider.market()

    if "research" in scopes:
        @server.tool(annotations=readonly, structured_output=True)
        def get_sector_rankings() -> dict:
            """Top industries and permitted concepts by average change and estimated L1 active flows."""
            return provider.research()

    if "quotes" in scopes:
        @server.tool(annotations=readonly, structured_output=True)
        def get_batch_quotes(codes: list[str]) -> dict:
            """Check up to eight distinct stock codes and permitted ETFs, with per-symbol quote times."""
            return provider.quotes(codes)

    if "screen" in scopes:
        @server.tool(annotations=readonly, structured_output=True)
        def screen_cached_stocks(
            keys: list[Literal["rps120_ge70", "rps50_ge70", "ma20_up", "above_ma20",
                               "ma_bull_full", "sector_strong"]],
            industry: str = "", concept: str = "", limit: int = 8,
        ) -> dict:
            """AND up to six closed-day factors, optionally within one sector. Sorted by RPS120. Not live."""
            if not keys or len(keys) != len(set(keys)) or (industry and concept):
                raise ValueError("Choose distinct factors and at most one sector")
            if concept and "concept" not in scopes:
                raise ValueError("Concept scope disabled")
            return provider.screen(mode="factor", keys=keys, industry=industry, concept=concept, limit=limit)

    return server
