"""Local process and stdio tests. No network, Keychain, or remote tunnel."""
import asyncio
from io import BytesIO
import json
import subprocess
import sys
import threading
import time

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_server.tunnel import control as c


@pytest.fixture
def local(tmp_path, monkeypatch):
    state = tmp_path / "mock"
    state.mkdir(mode=0o700)
    config = state / "mock.json"
    config.write_text(json.dumps({"tunnel_id": "tunnel_" + "a"*32, "https_proxy": ""}))
    config.chmod(0o600)
    monkeypatch.setattr(c, "STATE", state)
    return state


def test_config_no_extra_settings(local):
    assert c.settings()["https_proxy"] == ""
    path = local / "mock.json"
    path.chmod(0o644)
    with pytest.raises(c.Failure):
        c.settings()
    path.chmod(0o600)
    cfg = c.settings()
    for extra in (dict(command="other"), dict(https_proxy="http://example.org"),
                  dict(tunnel_id="malformed"), dict(api_key="forbidden")):
        path.write_text(json.dumps({**cfg, **extra}))
        with pytest.raises(c.Failure):
            c.settings()


def test_block_reentry_and_stop_without_signalling_others(local):
    with (local / "mock.lock").open("a") as stream:
        assert not c.locked(stream)
        with pytest.raises(c.Failure, match="第二个"):
            c.control("start")
    c.control("stop")


@pytest.mark.parametrize("message", [b'{"status":402}', b'payment required', b'insufficient_quota',
                                     b'{"status":401}', b'connection refused'])
def test_fail_closed_no_raw_output(message, capsys):
    fail = []
    c.watch(BytesIO(message+b" NEVER_LOG_THIS"), fail)
    assert fail and "NEVER_LOG_THIS" not in fail[0]
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("event", ["timeout", "stop", "billing"])
def test_end_foreground_process(local, monkeypatch, event):
    client = local / "fake"
    client.write_text("#!"+sys.executable+"\nimport time\nfrom pathlib import Path\n"
                      "Path('started').touch()\n"
                      + ("print('billing required',flush=True)\n" if event=="billing" else "")
                      + "time.sleep(30)\n")
    client.chmod(0o700)
    monkeypatch.setattr(c, "CLIENT", client)
    monkeypatch.setattr(c, "credential", lambda stop: "offline")
    monkeypatch.setattr(c, "SECONDS", 1 if event=="timeout" else 4)
    monkeypatch.setattr(c, "ready", lambda d: True)
    monkeypatch.setattr(c, "preflight", lambda: {"https_proxy": ""})
    monkeypatch.setattr(c, "profile", lambda d, cfg: local / "unused")
    monkeypatch.setattr(c.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([],1))
    procs = []
    factory = c.subprocess.Popen
    def capture(*args, **kwargs):
        procs.append(factory(*args, **kwargs))
        return procs[-1]
    monkeypatch.setattr(c.subprocess, "Popen", capture)
    if event=="stop":
        thread=threading.Thread(target=c.control,args=("start",))
        thread.start()
        for _ in range(100):
            if list(local.glob("*/started")):
                break
            time.sleep(.02)
        assert list(local.glob("*/started"))
        c.control("stop")
        thread.join(2)
        assert not thread.is_alive()
    elif event=="billing":
        with pytest.raises(c.Failure, match="计费"):
            c.control("start")
    else:
        c.control("start")
    assert len(procs)==1 and procs[0].poll() is not None
    assert not any(p.is_dir() for p in local.iterdir())


def test_mock_command_isolation(local):
    async def run():
        p = StdioServerParameters(command="/usr/bin/env", args=["-i","PATH=/usr/bin:/bin",
            str(c.PYTHON),"-I","-B",str(c.TARGET)],cwd=str(local),
            env={"CONTROL_PLANE_API_KEY":"MUST_NOT_INHERIT"})
        async with stdio_client(p) as streams, ClientSession(*streams) as session:
            await session.initialize()
            assert {t.name for t in (await session.list_tools()).tools} == {
                "get_mock_stock_quote", "get_mock_market_overview"}
            await session.call_tool("get_mock_market_overview", {})
            quote = await session.call_tool("get_mock_stock_quote", {"code":"MOCK-B"})
            assert quote.structured_content["data_kind"]=="MOCK"
            assert (await session.call_tool("get_mock_stock_quote", {"code":"600519.SH"})).is_error
            assert (local / "calls").read_bytes() == b"MQ"
    asyncio.run(run())
