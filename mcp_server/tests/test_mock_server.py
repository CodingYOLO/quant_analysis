"""Protocol and data-boundary checks for the synthetic MCP service."""

from __future__ import annotations

import asyncio
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_server.data_access import MockDataAccess


def test_mock_data_never_uses_real_symbols() -> None:
    access = MockDataAccess()
    assert access.market_overview()["data_kind"] == "MOCK"
    assert access.stock_quote("MOCK-A")["data_kind"] == "MOCK"
    try:
        access.stock_quote("600000.SH")
    except ValueError:
        pass
    else:
        raise AssertionError("Real symbol unexpectedly accepted")


def test_stdio_tool_discovery_and_calls() -> None:
    root = Path(__file__).resolve().parents[2]
    python = root / ".venv-mcp" / "bin" / "python"

    async def run() -> None:
        params = StdioServerParameters(
            command=str(python), args=[str(root / "mcp_server" / "launch.py")], cwd="/private/tmp"
        )
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                catalog = await session.list_tools()
                assert {t.name for t in catalog.tools} == {
                    "get_mock_market_overview", "get_mock_stock_quote"
                }
                market = await session.call_tool("get_mock_market_overview", {})
                quote = await session.call_tool("get_mock_stock_quote", {"code": "MOCK-A"})
                assert market.structured_content["data_kind"] == "MOCK"
                assert quote.structured_content["symbol"] == "MOCK-A"
                assert "MOCK" in quote.structured_content["notice"]

    asyncio.run(run())
