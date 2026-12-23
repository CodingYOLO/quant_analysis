"""Only controlled loopback traffic and synthetic session state."""
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import real_access
from mcp_server.tests.test_financial_tools import env
from mcp_server.tests.test_owner_session import local, tmp_path
from mcp_server.tunnel import real_service as svc, owner_session as auth


def test_resources_share_only_their_website_window(tmp_path,monkeypatch):
    monkeypatch.setattr(svc.c, "STATE",tmp_path)
    ticks = [100.]
    sleeps = []
    def advance(n):
        sleeps.append(n)
        ticks[0]+=n
    monkeypatch.setattr(svc,"time",SimpleNamespace(monotonic=lambda:ticks[0], sleep=advance))
    def send(path):
        svc.before_read("/api/mcp/"+path,lambda:None)
    for path in ("market","research?scope=research","technical?code=SECRET","v2/study",
                 "quotes","screen","status","status"):
        send(path)
    assert not sleeps
    send("market?view=last_close")
    send("research?scope=close_flow&scope=close_industry")
    send("v2/rotation")
    send("technical?code=PRIVATE")
    assert sleeps==pytest.approx([1.1,1,3,5])
    assert (tmp_path/"resident.routes").stat().st_mode & 0o077 == 0
    assert all(x not in (tmp_path/"resident.routes").read_text() for x in ("PRIVATE","SECRET","scope"))
    for _ in range(15):
        send("v2/volume")
    assert len(sleeps)==19 and ticks[0]<200


def test_no_replay_no_output_or_credential_read_after_revocation_during_wait(env,local,monkeypatch):
    ticks=[10.]
    env.grant({"market"})
    def revoke(n):
        ticks[0]+=n
        assert auth.exchange("revoke")=="ok"
    svc.time.monotonic=lambda:ticks[0]
    svc.time.sleep=revoke
    monkeypatch.setattr(real_access,"dotenv_values",lambda *_:pytest.fail("late credential access"))
    with auth.serve(local.session):
        guard=svc.ArchiveRequest({},recipient="real")
        with pytest.raises(ToolError):
            with guard.authorized("get_market_overview","breadth"):
                real_access._BEFORE_GET.get()("/api/mcp/market")
                real_access.P0RealAccess().market()
        assert real_access._BEFORE_GET.get() is None
        assert len(local.prompts)==1 and auth.exchange("current")=="denied"


def test_cross_process_lock_and_pre_v3_history(env,local):
    env.grant({"market"})
    previous=local.root/"resident.attempts"
    previous.write_text("[1,2,3,4,5,6]")
    previous.chmod(0o600)
    with auth.serve(local.session):
        with svc.ArchiveRequest({},recipient="real").authorized("get_market_overview","breadth"):
            with pytest.raises(ToolError,match="串行"):
                with svc.ArchiveRequest({},recipient="codex").authorized("get_market_overview","breadth"):
                    pytest.fail("two reads in flight")
        for _ in range(9):
            with svc.ArchiveRequest({},recipient="codex").authorized("get_market_overview","breadth"):
                pass
        assert len(local.prompts)==1 and previous.read_text()=="[1,2,3,4,5,6]"
