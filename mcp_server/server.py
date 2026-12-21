"""Local STDIO MCP proof of concept. It never imports the production web app."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from mcp_server.data_access import DataAccess, MockDataAccess


def build_server(access: DataAccess | None = None) -> MCPServer:
    provider = access if access is not None else MockDataAccess()
    server = MCPServer(
        "astock-mock",
        instructions=(
            "All results are synthetic MOCK fixtures, never live A-share data. "
            "State the MOCK status in every answer. Use these tools only when the user explicitly requests "
            "a mock or simulation test; never use them as fallback for unavailable real financial data."
        ),
    )

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def get_mock_market_overview() -> dict:
        """Return a synthetic market overview, explicitly labeled MOCK."""
        return provider.market_overview()

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def get_mock_stock_quote(code: str) -> dict:
        """Return a synthetic quote for MOCK-A or MOCK-B; no real stock codes."""
        return provider.stock_quote(code)

    return server


if __name__ == "__main__":
    build_server().run(transport="stdio")
