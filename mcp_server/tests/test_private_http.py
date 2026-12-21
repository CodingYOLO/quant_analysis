"""Streamable HTTP feasibility, MOCK-only ASGI. No TCP, account or OAuth server."""
import asyncio
import secrets

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from starlette.responses import Response

from mcp_server.server import build_server


def test_authenticated_mock_http_discovery_and_call():
    async def run():
        server = build_server()
        app = server.streamable_http_app(json_response=True, stateless_http=True)
        expected = "Bearer " + secrets.token_urlsafe(16)

        async def gated(scope, receive, send):
            auth = dict(scope["headers"]).get(b"authorization", b"")
            if not secrets.compare_digest(auth, expected.encode()):
                return await Response(status_code=401)(scope, receive, send)
            await app(scope, receive, send)

        # All traffic stays in this Python process.
        url = "http://127.0.0.1:9999/mcp"
        async with server.session_manager.run(), httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=gated), trust_env=False) as client:
            assert (await client.post(url)).status_code == 401
            assert (await client.post(url, headers={"Authorization": "Bearer invalid"})).status_code == 401
            client.headers["Authorization"] = expected
            async with streamable_http_client(url, http_client=client) as streams, ClientSession(*streams) as session:
                await session.initialize()
                assert {t.name for t in (await session.list_tools()).tools} == {
                    "get_mock_stock_quote", "get_mock_market_overview"}
                result = await session.call_tool("get_mock_market_overview", {})
                assert result.structured_content["data_kind"] == "MOCK"
    asyncio.run(asyncio.wait_for(run(), timeout=10))
