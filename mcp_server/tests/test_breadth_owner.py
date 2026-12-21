"""No real dialog, keychain access, network or data. Personal Mac policy tests."""
from datetime import datetime
import json
import subprocess
from types import SimpleNamespace

import pytest

from mcp_server.close_breadth import TAG, project_close
from mcp_server.p0_preview import SHANGHAI
from mcp_server.tunnel import breadth_control as runner

NOW = datetime(2026, 12, 21, 17, tzinfo=SHANGHAI)
ARCHIVE = dict(schema=TAG, data_kind="MOCK", trade_date="2026-12-21", session="after_close",
               live=False, as_of="15:00:05", saved_at="15:00:32", total=1400, up=700, down=600, flat=100)


@pytest.mark.parametrize("changes", [
    {"saved_at":"14:59:58"}, {"as_of":"15:00:33"}, {"as_of":"14:59:59"}, {"saved_at":"15:09:00"},
    {"total":1399}, {"trade_date":"2026-12-18"}, {"data_kind":"REAL"}, {"live":True},
    {"session":"continuous_pm"}, {"up":True}, {"extra":"PRIVATE"}, {"down":-1}])
def test_reject_archive_drift(changes):
    with pytest.raises(ValueError):
        project_close({**ARCHIVE, **changes}, now=NOW, mock=True)


def test_cannot_pass_replay_during_session_or_in_other_mode():
    for t in (NOW.replace(hour=10), NOW.replace(hour=15,minute=1), NOW.replace(day=22)):
        with pytest.raises(ValueError):
            project_close(ARCHIVE, now=t, mock=True)
    with pytest.raises(ValueError):
        project_close(ARCHIVE, now=NOW)


def test_default_denies_network_and_reused_mock(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    path=tmp_path/"breadth.json"
    path.write_bytes(runner.EXAMPLE.read_bytes())
    path.chmod(0o600)
    cfg=runner.read_config(path)
    assert not cfg["enabled"] and not cfg["archive_enabled"]
    ident="tunnel_"+"c"*32
    mock="tunnel_"+"f"*32
    monkeypatch.setattr(runner.control, "STATE", tmp_path)
    monkeypatch.setattr(runner, "LOCAL", path)
    monkeypatch.setattr(runner.control, "preflight", lambda: {"tunnel_id":mock})
    monkeypatch.setattr(runner.control, "credential", lambda _: pytest.fail("keychain touched"))
    channel = tmp_path / "real.json"
    channel.write_text(json.dumps(dict(name="astock-real", tunnel_id=ident, https_proxy="")))
    channel.chmod(0o600)
    for value in [cfg, {**cfg, "enabled":True, "tunnel_id":mock},
                  {**cfg, "enabled":True, "tunnel_id":ident}, {**cfg, "enabled":True}]:
        path.write_text(json.dumps(value))
        with pytest.raises(runner.control.Failure):
            runner.main("start")
    monkeypatch.setattr(runner, "ENABLED", {"market"})
    assert runner.authorized({**cfg,"enabled":True},mock)["tunnel_id"]==ident
    channel.write_text(json.dumps(dict(name="astock-real", tunnel_id=mock, https_proxy="")))
    with pytest.raises(runner.control.Failure):
        runner.authorized({**cfg, "enabled":True}, mock)
    path.chmod(0o644)
    with pytest.raises(runner.control.Failure):
        runner.read_config(path)
    path.chmod(0o600)
    path.write_text(json.dumps({**cfg, "arbitrary":"invalid"}))
    with pytest.raises(runner.control.Failure):
        runner.read_config(path)


def test_each_request_requires_a_new_approval():
    log=[]
    permissions=iter([True,False,None,"not-a-bool",True])
    access=SimpleNamespace(market=lambda:log.append("read"), close=lambda:log.append("close"))
    gate=runner.OwnerRead(access, lambda:next(permissions))
    gate.market()
    for _ in range(3):
        with pytest.raises(PermissionError):
            gate.market()
    gate.market()
    assert log == ["read","close"]*2


def test_timeout_never_confirms(tmp_path,monkeypatch):
    helper=tmp_path/"check"
    helper.touch(mode=0o700)
    def timeout(*a,**kw):
        raise subprocess.TimeoutExpired("synthetic",26)
    monkeypatch.setattr(runner.subprocess,"run",timeout)
    assert runner.confirm(helper) is False


def test_cleanup_on_read_error():
    log=[]
    def fail():
        raise RuntimeError("synthetic")
    access=SimpleNamespace(market=fail, close=lambda:log.append("closed"))
    with pytest.raises(RuntimeError):
        runner.OwnerRead(access,lambda:True).market()
    assert log==["closed"]


def test_personal_profile_has_only_fixed_child(monkeypatch,tmp_path):
    def inspect(directory,cfg,command,name):
        assert command.startswith("/usr/bin/env -i PATH=/usr/bin:/bin ")
        assert "CONTROL_PLANE_API_KEY" not in command and "mock" not in command
        assert command.endswith("breadth_control.py child "+str(directory))
        assert name=="astock-real"
        return True
    monkeypatch.setattr(runner.control,"stdio_profile",inspect)
    assert runner.profile(tmp_path,{})
