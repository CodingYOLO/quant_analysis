"""Exercise the actual STDIO registry and managed transport with an offline MOCK Web stub."""
import asyncio
import sys
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def test_v1_stdio_scope_and_fixed_paths():
    program = """
from mcp_server.real_server import build_real_server
from mcp_server.ssh_tunnel import ManagedRealAccess
class Offline:
    def _read_web(self, path):
        return {"data_kind":"MOCK", "path":path}
provider = ManagedRealAccess()
provider._ensure = lambda: None
provider._access = Offline()
build_real_server(provider, features={"market","research","quotes","screen"}).run(transport="stdio")
"""
    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-c", program],
                                       cwd=str(Path(__file__).resolve().parents[2]))
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            catalog = (await session.call_tool("get_data_capabilities", {})).structured_content
            names = {t.name for t in (await session.list_tools()).tools}
            assert names == {item["name"] for item in catalog["enabled_tools"]}
            assert len(names) == 6
            for name, args, path in [
                ("get_market_overview", {}, "/api/mcp/market"),
                ("get_sector_rankings", {}, "/api/mcp/research"),
                ("get_batch_quotes", {"codes": ["600001.SH"]}, "/api/mcp/quotes?codes=600001.SH"),
                ("screen_cached_stocks", {"keys": ["ma20_up"]},
                 "/api/mcp/screen?mode=factor&keys=ma20_up&industry=&concept=&limit=8"),
                ("get_real_stock_snapshot", {"code": "invalid"}, None),
                ("screen_cached_stocks", {"keys": ["ma20_up"], "concept": "MOCK"}, None),
                ("screen_cached_stocks", {"keys": ["unknown"]}, None),
            ]:
                result = await session.call_tool(name, args)
                if path is None:
                    assert result.is_error
                else:
                    assert result.structured_content == {"data_kind": "MOCK", "path": path}

    asyncio.run(run())
