"""Separate real-data MCP service; MOCK tools and their fixtures stay isolated."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from mcp_server.catalog import get_data_capabilities as read_capabilities
from mcp_server import batch_output
from mcp_server.real_access import P0RealAccess
from mcp_server.v1 import ENABLED, RULES, check_breadth, screen_view, tool_enabled, validate


INSTRUCTIONS = (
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
)


def _codex_guard(*, resident=True):
    """Shared owner session and serial website access. The recipient stays fixed."""
    from pathlib import Path
    import plistlib
    from mcp_server.tunnel import real_service as svc, real_agent as agent

    class CodexRequest(svc.ArchiveRequest):
        def valid(self):
            svc.c.private(svc.c.STATE, True)
            if self.recipient:
                agent.check(agent.PLIST if agent.PLIST.exists() else agent.SAVED)
            return not svc.stopped()

        def confirm(self, options):
            # Only the owner-only helper in the validated installed release.
            # A pre-Codex helper rejects the new recipient-specific arguments.
            agent.check(agent.PLIST)
            definition = plistlib.loads(agent.PLIST.read_bytes())
            root = Path(definition["WorkingDirectory"])
            if (root.parent != agent.BASE or not root.name.startswith("release-")
                    or root.resolve(strict=True) != root or definition != agent.spec(root)):
                return False
            svc.c.private(root, True)
            return svc.owner.confirm(root/"approve", codex=True, **options)

    return CodexRequest(None, recipient="codex" if resident else None)


def build_real_server(access: P0RealAccess | None = None, *, features=ENABLED) -> MCPServer:
    provider = access or P0RealAccess()
    if not features:
        from mcp_server.tunnel.financial_tools import build
        guard = _codex_guard(resident=isinstance(provider, P0RealAccess))
        return build(guard, codex_access=provider, codex_instructions=INSTRUCTIONS)

    # Compatibility harness for pre-release tests with explicitly injected adapters.
    # launch_real never accepts features from user arguments or the environment.
    if access is None:
        raise ValueError("Explicit test scopes require an injected adapter")
    scopes = validate(features)

    def project(body, fn, *args):
        # Only offline, explicitly injected scopes can use the synthetic API fixtures.
        if access is not None and scopes != ENABLED and body.get("data_kind") == "MOCK":
            return body
        try:
            return fn(body, *args, now=datetime.now(timezone.utc))
        except (ValueError, TypeError, KeyError, OverflowError, AttributeError, RuntimeError):
            raise RuntimeError("Web response unavailable, out of scope or stale") from None
    server = MCPServer("astock-real-snapshot", instructions=INSTRUCTIONS)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def get_data_capabilities() -> dict:
        """Check which real financial queries are supported before answering about unavailable datasets; no upstream request."""
        return read_capabilities(scopes)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def get_real_stock_snapshot(code: str) -> dict:
        """Get one real A-share stock quote by 6-digit code and exchange suffix, e.g. 600519.SH; check freshness."""
        result = provider.stock_quote(code)
        if scopes - {"rules"} and result["available"]:
            try:
                result["session"] = provider.status()
            except RuntimeError:
                result["session"]["warning"] = "Feed status unavailable"
            # Legacy raw quotes lack per-row provenance. Never infer real-time L1 quality.
        return result

    readonly = ToolAnnotations(read_only_hint=True)
    if "rules" in scopes:
        @server.tool(annotations=readonly, structured_output=True)
        def describe_screen_rules() -> dict:
            """Explain the six approved website rules without accessing market or personal data."""
            return {"data_kind": "RULES", "rules": dict(RULES), "combination": "AND",
                    "ma20_up": "MA20 higher than three sessions earlier, both windows complete",
                    "order": "RPS120 descending then code; missing ranking values excluded",
                    "notice": "Definitions only. No actual matches or trading recommendations."}

    if "market" in scopes:
        @server.tool(annotations=readonly, structured_output=True)
        def get_market_overview() -> dict:
            """Market breadth and session status for fresh A-share samples. Check coverage before conclusions."""
            from mcp_server.breadth_only import project as breadth
            return project(check_breadth(provider.market()), breadth)

    if tool_enabled("research", scopes):
        @server.tool(annotations=readonly, structured_output=True)
        def get_sector_rankings() -> dict:
            """Top permitted groups by mean change and rising fraction. Estimated flows require flow scope."""
            return project(provider.research(), batch_output.rankings, scopes)

    if "quotes" in scopes:
        @server.tool(annotations=readonly, structured_output=True)
        def get_batch_quotes(codes: list[str]) -> dict:
            """Check up to eight distinct stock codes and permitted ETFs, with per-symbol quote times."""
            symbols = batch_output.symbols_for(codes, scopes)
            return project(provider.quotes(symbols), batch_output.quotes, symbols)

    if tool_enabled("screen", scopes):
        @server.tool(annotations=readonly, structured_output=True)
        def screen_cached_stocks(
            keys: list[Literal["rps120_ge70", "rps50_ge70", "ma20_up", "above_ma20",
                               "ma_bull_full", "sector_strong"]],
            industry: str = "", concept: str = "", limit: int = 8,
        ) -> dict:
            """AND closed-day factors. Check disclosure level, effective date and separate intraday evidence."""
            if not keys or len(keys) != len(set(keys)) or (industry and concept):
                raise ValueError("Choose distinct factors and at most one sector")
            if concept and "concept" not in scopes:
                raise ValueError("Concept scope disabled")
            view = screen_view(scopes)
            if view == "count" and (industry or concept):
                raise ValueError("Count scope is market-wide only")
            changes = "screen_changes" in scopes
            result = provider.screen(mode="factor", keys=keys, industry=industry, concept=concept,
                                     limit=limit, view=view, changes=changes)
            if view == "count":
                return project(result, batch_output.count)
            if result.get("data_kind") != "MOCK":
                raise RuntimeError("Detailed real screening requires the scoped production entry point")
            return result

    return server
