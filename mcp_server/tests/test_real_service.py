"""Offline resident tests. No credentials, website calls or live launchd jobs."""
import asyncio
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import plistlib
import subprocess
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server.tunnel import real_agent as agent, real_service as s

NOW = datetime(2026, 12, 21, 16, tzinfo=s.archive.SHANGHAI)


@pytest.fixture()
def local(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setattr(s.c, "STATE", tmp_path)
    for name in ("PAUSED", "STOP", "STATUS"):
        monkeypatch.setattr(s, name, tmp_path / name)
    monkeypatch.setattr(s, "policy", lambda: {})
    monkeypatch.setattr(s.c, "credential", lambda _: pytest.fail("unexpected Keychain access"))
    monkeypatch.setattr(s.owner, "confirm", lambda *a, **k: pytest.fail("unexpected prompt"))
    monkeypatch.setattr(s.archive, "collect", lambda: pytest.fail("unexpected archive read"))
    return tmp_path


@pytest.fixture()
def clock(local, monkeypatch):
    t = SimpleNamespace(now=NOW, prompt=0, read=0, allow=True)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return t.now
    def confirm(*a, **kw):
        assert kw == {"archive_check": True}
        t.prompt += 1
        return t.allow
    def read():
        t.read += 1
        return [t.now.date().isoformat(), "15:00:01", "15:00:02", t.now.isoformat()]
    monkeypatch.setattr(s, "datetime", Clock)
    monkeypatch.setattr(s, "time", SimpleNamespace(time=lambda:t.now.timestamp()))
    monkeypatch.setattr(s.owner, "confirm", confirm)
    monkeypatch.setattr(s.archive, "collect", read)
    return t


def test_standalone_prompt_spacing_without_rolling_count(clock):
    for i in range(10):
        clock.now = NOW + timedelta(seconds=5*i)
        assert s.ArchiveRequest({})()["archive_verified"]
    for seconds in (46, 49):
        clock.now = NOW + timedelta(seconds=seconds)
        with pytest.raises(ToolError, match="限流"):
            s.ArchiveRequest({})()
    assert clock.prompt == 10
    clock.now = NOW + timedelta(seconds=50)
    assert s.ArchiveRequest({})()["available"] is False


def test_expiry_denial_rollover_and_cache(clock, monkeypatch):
    q = s.ArchiveRequest({})
    for delta in (0, 6, 900, 901+5):
        clock.now = NOW + timedelta(seconds=delta)
        assert not q()["live"]
    assert clock.prompt == 4 and clock.read == 2
    clock.now += timedelta(days=1)
    clock.allow = False
    with pytest.raises(ToolError, match="本人"):
        q()
    assert clock.read == 2
    clock.now += timedelta(seconds=6)
    clock.allow = True
    assert q()["trade_date"] == clock.now.date().isoformat() and clock.read == 3
    clock.now += timedelta(hours=1)
    monkeypatch.setattr(s.archive, "collect", lambda: ["private"])
    with pytest.raises(ToolError) as err:
        q()
    assert "private" not in str(err.value)


def test_owner_revoked_during_dialog(clock, monkeypatch):
    def revoke(*a, **kw):
        s.PAUSED.touch()
        return True
    monkeypatch.setattr(s.owner, "confirm", revoke)
    with pytest.raises(ToolError):
        s.ArchiveRequest({})()
    assert not clock.read


def test_no_data_during_start_discovery_or_before_close(local, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.replace(hour=10)
    monkeypatch.setattr(s, "datetime", Clock)
    server = s.archive.server_for(s.ArchiveRequest({}))
    async def exercise():
        assert [t.name for t in await server.list_tools()] == ["get_market_overview"]
        for name, args in [("get_market_overview", {}), ("get_market_overview", {"key":1}),
                           ("get_batch_quotes", {})]:
            with pytest.raises(ToolError):
                await server.call_tool(name, args)
    asyncio.run(exercise())


def test_monitor_stays_online_past_10min(local, monkeypatch):
    ticks = iter([0, 1, 300, 601, 905, 86405])
    monkeypatch.setattr(s, "time", SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda _:None))
    observed = []
    def record(label, pid):
        observed.append(label)
        if len(observed) == 5:
            s.PAUSED.touch()
    monkeypatch.setattr(s, "state", record)
    monkeypatch.setattr(s.channel, "polled", lambda *a: True)
    assert s.monitor(SimpleNamespace(pid=1, poll=lambda:None), local, set()) == "stopped"
    assert observed == ["online"]*5


@pytest.mark.parametrize("hard", ["scope_or_auth","billing","auth_or_quota"])
def test_network_recovers_then_stops_on_hard_failure(local, monkeypatch, hard):
    calls = []
    key = []
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(s, "time", SimpleNamespace(time=lambda:100,
        monotonic=lambda:clock.now, sleep=lambda n:setattr(clock, "now", clock.now+n)))
    monkeypatch.setattr(s.c, "credential", lambda _:key.append(1) or "offline")
    def connect(*args):
        calls.append(clock.now)
        return hard if len(calls) == 4 else "network"
    monkeypatch.setattr(s, "connect", connect)
    assert s.supervise({}) == hard
    assert calls == [0,5,20,50] and key == [1]
    assert "offline" not in s.STATUS.read_text()


@pytest.mark.parametrize("text,expected", [(b'{"status":402}', "billing"), (b"payment", "billing"),
    (b'{"status":429}', "auth_or_quota"), (b'HTTP 401', "auth_or_quota"),
    (b"tls handshake failed", "auth_or_quota"), (b"connection refused", "network"),
    (b"i/o timeout", "network"), (b"HTTP 503", "network"), (b"ts=19:34:45.402", None)])
def test_sanitized_events(text, expected):
    assert s.c.inspect_line(text) == expected


def test_control_plane_outage_is_retryable(local, monkeypatch):
    monkeypatch.setattr(subprocess,"run",lambda *a,**kw:
        subprocess.CompletedProcess([],1,stderr=b"connection refused"))
    with pytest.raises(s.channel.TemporaryNetworkError):
        s.channel.metadata(local, {}, "unused", "unused")


def test_plist_and_child_isolation(local, monkeypatch):
    data = agent.spec(local)
    assert data["RunAtLoad"] and data["KeepAlive"] == {"SuccessfulExit":False}
    assert "EnvironmentVariables" not in data
    assert b"API_KEY" not in plistlib.dumps(data)
    monkeypatch.setattr(s.c, "stdio_profile", lambda d,c,cmd,n:cmd)
    cmd = s.profile(local,{})
    assert cmd.startswith("/usr/bin/env -i ") and cmd.endswith("real_service.py child")
    monkeypatch.setenv("CONTROL_PLANE_API_KEY","sentinel")
    with pytest.raises(s.c.Failure):
        s.child()


def test_disabled_agent_stays_off_stop_restart_and_enable(local, monkeypatch):
    root = local/"release-demo"
    root.mkdir(mode=0o700)
    for k,v in dict(BASE=local,PLIST=local/"auto",SAVED=local/"manual").items():
        monkeypatch.setattr(agent,k,v)
    agent.SAVED.write_bytes(plistlib.dumps(agent.spec(root)))
    agent.SAVED.chmod(0o600)
    jobs = []
    def launch(action, *args):
        if action == "bootout":
            jobs.clear()
        elif action == "bootstrap":
            jobs.append(args[1])
        return 0
    monkeypatch.setattr(agent, "loaded", lambda:bool(jobs))
    monkeypatch.setattr(agent, "launch", launch)
    monkeypatch.setattr(s.c, "single_client", lambda:open(os.devnull))
    agent.main("enable")
    assert jobs == [str(agent.PLIST)] and agent.PLIST.exists()
    agent.main("restart")
    assert len(jobs) == 1
    agent.main("stop")
    assert s.PAUSED.exists() and not jobs
    agent.main("disable")
    assert not agent.PLIST.exists() and agent.SAVED.exists()
    agent.main("start")
    assert jobs == [str(agent.SAVED)] and not agent.PLIST.exists()


def test_status_distinguishes_recent_and_stale(local,monkeypatch,capsys):
    monkeypatch.setattr(agent,"loaded",lambda:True)
    s.state("online",123)
    for age,label in [(10,"在线"),(120,"过期"),(None,"过期")]:
        monkeypatch.setattr(agent,"poll_age",lambda _:age)
        agent.status()
        assert label in capsys.readouterr().out
