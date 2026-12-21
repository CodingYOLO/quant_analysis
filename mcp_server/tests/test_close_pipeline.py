"""Synthetic archive -> real Web stack -> owner gate -> STDIO in isolation."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_server.verify_breadth import compare_close
from mcp_server.tests.test_breadth_owner import NOW

ROOT = Path(__file__).resolve().parents[2]


def test_archive_to_authenticated_mcp(tmp_path):
    python = ROOT / ".venv" / "bin" / "python"
    if not python.is_file():
        pytest.skip("Requires the separate existing website environment")
    script = r"""
from pathlib import Path
import runpy, sys, pytest
ns=runpy.run_path('tests/test_mcp_batch_release.py')
p=Path(sys.argv[1])
ns["create_archive"](p)
with pytest.MonkeyPatch.context() as patch:
    _,write=ns["setup_flags"](p,patch)
    c=ns["archive_client"](p,write,patch)
    url="/api/mcp/market"
    assert c.get(url).status_code==401
    print(c.get(url,headers={"X-Test":"MOCK"}).text)
"""
    reply = subprocess.run([python,"-B","-c",script,str(tmp_path)],check=True,cwd=ROOT,
                           capture_output=True,timeout=15).stdout
    body = json.loads(reply)
    assert b"PRIVATE" not in reply and b"ts_code" not in reply
    async def exercise(granted, allow_close):
        child = """
import json,sys
from types import SimpleNamespace
from mcp_server.breadth_only import build_breadth_server
from mcp_server.tunnel.breadth_control import OwnerRead
from mcp_server.tests.test_breadth_owner import NOW
access=SimpleNamespace(market=lambda:json.loads(sys.argv[1]),close=lambda:None)
gate=OwnerRead(access,lambda:sys.argv[2]=="yes")
build_breadth_server(gate,features={"market"},mock=True,clock=lambda:NOW,
                     allow_close=sys.argv[3]=="yes").run(transport="stdio")
"""
        cmd=StdioServerParameters(command=sys.executable,cwd=str(ROOT),
            args=["-B","-c",child,json.dumps(body),granted,allow_close])
        async with stdio_client(cmd) as streams, ClientSession(*streams) as session:
            await session.initialize()
            assert [t.name for t in (await session.list_tools()).tools]==["get_market_overview"]
            result=await session.call_tool("get_market_overview",{})
            assert result.is_error == (granted!="yes" or allow_close!="yes")
            return result.structured_content
    for args in [("no","yes"),("yes","no")]:
        assert asyncio.run(asyncio.wait_for(exercise(*args),10)) is None
    output = asyncio.run(asyncio.wait_for(exercise("yes","yes"),10))
    assert output["trade_date"] == "2026-12-21" and output["market_state"] == "after_close"
    assert output["included"] == 1000 and output["up_ratio"] == .5
    assert not output["live"] and output["data_kind"] == "MOCK"
    assert compare_close(body, output, now=NOW, mock=True) == "match"
    assert compare_close(body, {**output, "live":True}, now=NOW, mock=True) == "mismatch"
    assert compare_close(body, {**output, "up":501}, now=NOW, mock=True) == "mismatch"
    assert compare_close(body, {**output, "trade_date":"2026-12-18"}, now=NOW, mock=True) == "different_sample"
    assert compare_close(body, output, now=NOW) == "unavailable"
