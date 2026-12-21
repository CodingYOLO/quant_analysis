"""The P0a catalog must match actual real MCP tool discovery."""

from __future__ import annotations

import asyncio
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_server.catalog import get_data_capabilities


def test_catalog_only_marks_implemented_tools_enabled() -> None:
    catalog = get_data_capabilities()
    assert {item["name"] for item in catalog["enabled_tools"]} == {
        "get_data_capabilities", "get_real_stock_snapshot"
    }
    assert {item["priority"] for item in catalog["not_enabled"]} == {"P0", "P1", "P2", "P3"}
    catalog["enabled_tools"].clear()
    assert len(get_data_capabilities()["enabled_tools"]) == 2


def test_real_catalog_stdio_without_financial_query() -> None:
    root = Path(__file__).resolve().parents[2]

    async def run() -> None:
        params = StdioServerParameters(
            command=str(root / ".venv-mcp" / "bin" / "python"),
            args=[str(root / "mcp_server" / "launch_real.py")], cwd="/private/tmp",
        )
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                names = {tool.name for tool in (await session.list_tools()).tools}
                result = await session.call_tool("get_data_capabilities", {})
                assert result.is_error is False
                assert names == {item["name"] for item in result.structured_content["enabled_tools"]}

    asyncio.run(run())
