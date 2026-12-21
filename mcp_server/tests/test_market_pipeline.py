"""MOCK-only end-to-end STDIO -> fixed GET -> ASGI -> synthetic memory.

Use the two existing interpreters and an in-process ASGI client instead of a
network listener. The adapter never gets access to a real credential or socket.
"""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest


ROOT = Path(__file__).resolve().parents[2]


def web_response():
    from datetime import datetime
    from fastapi import Depends, FastAPI, HTTPException
    from fastapi.security import HTTPBasic
    from fastapi.testclient import TestClient
    from app.data.fullpush.snapshot import MarketSnapshot
    from app.strategy import realtime_hub as hub
    from app.web import mcp_readonly as web
    from mcp_server.p0_preview import SHANGHAI, source_status
    from types import SimpleNamespace

    now = datetime(2026, 12, 21, 10, tzinfo=SHANGHAI).timestamp()
    snap = MarketSnapshot()
    snap.update_many([dict(ts_code=f"60000{i}.SH", price=10+i, prev_close=10, vol=100,
                           pct_chg=i*10, ts=now-2, private="NEVER_EXPORT") for i in range(3)])

    def auth(credentials=Depends(HTTPBasic())):
        if (credentials.username, credentials.password) != ("MOCK", "MOCK"):
            raise HTTPException(401)
        return "MOCK"

    web.time = SimpleNamespace(time=lambda: now, monotonic=lambda: now)
    web._status = lambda: dict(data_kind="MOCK", **source_status(
        now=datetime.fromtimestamp(now, SHANGHAI), trade_day=True, running=True,
        source="全推", snapshot_updated_at=now, fullpush_updated_at=now))
    hub.snapshot = lambda: snap
    app = FastAPI()
    app.include_router(web.make_router(auth, features={"market"}))
    request = json.load(sys.stdin)
    api = TestClient(app)
    assert api.get(request["path"]).status_code == 401
    response = api.get(request["path"], headers=request["headers"])
    assert response.status_code == 200
    print(response.text)


def serve(*, breadth_only=False):
    from mcp_server.real_access import P0RealAccess
    from mcp_server.real_server import build_real_server

    class OfflineHTTP:
        status = 200
        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1" and timeout == 5

        def request(self, method, path, headers):
            assert (method, path) == ("GET", "/api/mcp/market")
            self.payload = subprocess.run(
                [str(ROOT / ".venv/bin/python"), "-m", "mcp_server.tests.test_market_pipeline", "web"],
                input=json.dumps(dict(path=path, headers=headers)).encode(),
                stdout=subprocess.PIPE, check=True, timeout=10).stdout

        def getresponse(self):
            return self

        def read(self, size):
            return self.payload[:size]

        def close(self):
            pass

    with patch("mcp_server.real_access.dotenv_values", return_value=dict(WEB_USERNAME="MOCK", WEB_PASSWORD="MOCK")), \
            patch("mcp_server.real_access.http.client.HTTPConnection", OfflineHTTP):
        if breadth_only:
            from datetime import datetime
            from mcp_server.breadth_only import build_breadth_server
            from mcp_server.p0_preview import SHANGHAI
            server = build_breadth_server(P0RealAccess(), features={"market"}, mock=True,
                                          clock=lambda: datetime(2026, 12, 21, 10, tzinfo=SHANGHAI))
        else:
            server = build_real_server(P0RealAccess(), features={"market"})
        server.run(transport="stdio")


def test_market_pipeline():
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def run():
        params = StdioServerParameters(command=sys.executable, cwd=str(ROOT),
                                       args=["-m", "mcp_server.tests.test_market_pipeline", "server"])
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            assert names == {"get_market_overview", "get_real_stock_snapshot", "get_data_capabilities"}
            result = await session.call_tool("get_market_overview", {})
            assert not result.is_error, result.content
            body = result.structured_content
            assert body["data_kind"] == "MOCK" and body["coverage"]["coverage_ratio"] == 1
            assert body["overview"]["breadth"] == {"up": 2, "down": 0, "flat": 1, "up_ratio": .666667}
            assert "NEVER_EXPORT" not in str(result) and "600001.SH" not in str(result)
    asyncio.run(run())


def test_timeout_never_fetches_again():
    from mcp_server.real_access import P0RealAccess
    with patch("mcp_server.real_access.dotenv_values", return_value=dict(WEB_USERNAME="MOCK", WEB_PASSWORD="MOCK")), \
            patch("mcp_server.real_access.http.client.HTTPConnection") as connection:
        connection.return_value.getresponse.side_effect = TimeoutError
        with pytest.raises(RuntimeError):
            P0RealAccess().market()
        assert connection.call_count == 1
        connection.return_value.close.assert_called_once()


if __name__ == "__main__":
    if sys.argv[1] == "web":
        web_response()
    else:
        serve(breadth_only=sys.argv[1] == "breadth")


def test_mac_rejects_older_or_overbroad_market_results():
    from mcp_server.v1 import check_breadth
    data = dict(data_kind="MOCK", status={}, coverage=dict(snapshot_a_shares=2, included=1, coverage_ratio=.5),
                overview=dict(stock_count=1, breadth=dict(up=1, flat=0, down=0, up_ratio=1.)))
    assert check_breadth(data)["coverage"]["included"] == 1
    with pytest.raises(RuntimeError):
        check_breadth(dict(data, watch=["not allowed"]))
    with pytest.raises(RuntimeError):
        check_breadth(dict(data, status={"private": "not allowed"}))
    with pytest.raises(RuntimeError):
        check_breadth(dict(data, warnings=[{"private": "not allowed"}]))
    data["overview"]["breadth"]["down"] = 1
    with pytest.raises(RuntimeError):
        check_breadth(data)
