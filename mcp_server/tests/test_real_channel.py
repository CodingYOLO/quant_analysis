"""Offline policy tests. No credentials, external requests or financial providers."""
import asyncio
from io import BytesIO
import json
import subprocess
import sys

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from mcp_server.tunnel import real_channel as rc
from mcp_server.tunnel import control as c

REAL = "tunnel_" + "a" * 32
MOCK = "tunnel_" + "b" * 32


@pytest.fixture
def local(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setattr(c, "STATE", tmp_path)
    for filename, data in (("real.json", dict(name=rc.NAME, tunnel_id=REAL, https_proxy="")),
                           ("mock.json", dict(tunnel_id=MOCK, https_proxy=""))):
        p = tmp_path / filename
        p.write_text(json.dumps(data))
        p.chmod(0o600)
    return tmp_path


@pytest.mark.parametrize("bad", [dict(tunnel_id=MOCK), dict(name="astock-agent"), dict(name="other"),
                                 dict(tunnel_id=""), dict(command="x"), dict(enabled=True),
                                 dict(https_proxy="http://invalid")])
def test_unique_fixed_channel(local, bad):
    path = local/"real.json"
    path.write_text(json.dumps({**rc.config(MOCK), **bad}))
    with pytest.raises(c.Failure):
        rc.config(MOCK)


@pytest.mark.parametrize("bad", [dict(name="unexpected"), dict(id=MOCK), dict(workspace_ids=[]),
                                 dict(workspace_ids=["a","b"]), dict(organization_ids=["other"]),
                                 dict(workspace_ids=["other"]), {}])
def test_scope_check(local, monkeypatch, bad):
    seen = []

    def lookup(args, **kwargs):
        assert args[1:-1] == ["admin", "--json", "tunnels", "get"]
        ident = args[-1]
        seen.append(ident)
        obj = dict(id=ident, name="astock-real" if ident==REAL else "astock-agent",
                   organization_ids=["personal"], workspace_ids=["one"])
        if ident == REAL:
            obj.update(bad)
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(obj).encode(), stderr=b"")

    monkeypatch.setattr(subprocess, "run", lookup)
    if bad:
        with pytest.raises(c.Failure):
            rc.verify_scope(local, rc.config(MOCK), {})
    else:
        rc.verify_scope(local, rc.config(MOCK), {})
        assert seen == [REAL, MOCK]


def test_require_real_poll(local, monkeypatch):
    monkeypatch.setattr(c, "ready", lambda _: True)
    results = iter([1, 0])

    def check(args, **kw):
        assert "--require-control-plane-poll" in args and "--pid" in args
        assert "CONTROL_PLANE_API_KEY" not in kw["env"]
        return subprocess.CompletedProcess(args, next(results))

    monkeypatch.setattr(subprocess, "run", check)
    assert not rc.polled(local, 123)
    assert rc.polled(local, 123)


def test_same_client_cannot_start_while_waiting_for_keychain(local, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 1))
    monkeypatch.setattr(c, "preflight", c.settings)
    monkeypatch.setattr(c, "credential", lambda _: pytest.fail("must not touch keychain"))
    with c.single_client():
        with pytest.raises(c.Failure, match="已有客户端"):
            rc.main()
    with c.single_client():
        pass


def test_no_connection_if_read_fails(local, monkeypatch):
    monkeypatch.setattr(c, "credential", lambda _: "synthetic")
    monkeypatch.setattr(c, "stdio_profile", lambda *a: local / "profile")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw:
                        subprocess.CompletedProcess([], 1, stderr=b"HTTP 403 private details"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("poller started"))
    with pytest.raises(c.Failure, match="鉴权") as err:
        rc.probe(local, rc.config(MOCK), local / "real.stop")
    assert "private details" not in str(err.value)


def test_empty_probe_has_no_financial_access():
    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-I", "-B", str(rc.HERE), "empty"])
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                assert not (await session.list_tools()).tools
                assert not (await session.list_resources()).resources
                assert not (await session.list_prompts()).prompts
    asyncio.run(run())


@pytest.mark.parametrize("msg", [b"billing limit", b"HTTP 403", b"HTTP 429"])
def test_abort_probe_on_failure(local, monkeypatch, msg):
    stopped = []
    monkeypatch.setattr(c, "credential", lambda _: "synthetic")
    monkeypatch.setattr(c, "stdio_profile", lambda *args: local / "profile")
    monkeypatch.setattr(rc, "verify_scope", lambda *args: None)
    monkeypatch.setattr(rc, "polled", lambda *args: False)
    monkeypatch.setattr(c, "terminate", stopped.append)
    proc = subprocess.CompletedProcess([], 0, stdout=BytesIO(msg))
    proc.pid = 1
    proc.poll = lambda: None
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kw: proc)
    with pytest.raises(c.Failure):
        rc.probe(local, rc.config(MOCK), local / "real.stop")
    assert stopped == [proc] and proc.stdout.closed
