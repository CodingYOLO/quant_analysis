"""Only controlled loopback traffic and synthetic session state."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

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


def test_arrival_jitter_and_combined_study_use_same_response_clock(tmp_path,monkeypatch):
    from mcp_server import v3_research_contract as wire
    monkeypatch.setattr(svc.c, "STATE", tmp_path)
    tick = [100.]
    arrivals = []
    latency = iter([.72, .01, .02, .11, .01, .01])
    def advance(seconds):
        tick[0] += seconds
    def arrive(*a, **kw):
        advance(next(latency))
        arrivals.append(tick[0])
    monkeypatch.setattr(svc, "time", SimpleNamespace(monotonic=lambda:tick[0], sleep=advance))
    with real_access.scheduled_reads(lambda p:svc.before_read(p,lambda:None)), patch(
            "mcp_server.real_access.dotenv_values",return_value={}), patch(
            "mcp_server.real_access.http.client.HTTPConnection") as connection:
        # In-memory fixtures only. Never read any credentials or open a socket.
        real_access.dotenv_values.return_value = dict.fromkeys(["WEB_USERNAME","WEB_PASSWORD"], "x")
        conn = connection.return_value
        conn.request.side_effect = arrive
        resp = conn.getresponse.return_value
        resp.status = 200
        resp.read.return_value = b"{}"
        api = real_access.P0RealAccess()
        for kind in ("industry","concept","stock","market"):
            tool = next(t for t,allowed in wire.TOOLS.items() if kind in allowed)
            params = {"kind":kind}
            if kind=="stock":
                params["code"]="600519.SH"
            api._read_web(wire.PATH,selection=wire.normalize(tool,params))
        api._read_web("/api/mcp/v2/study")
        api._read_web("/api/mcp/technical")
        assert len(arrivals)==6
        assert min(b-a for a,b in zip(arrivals,arrivals[1:5])) >= 5
        assert arrivals[5]-arrivals[4] < .1
        assert set(json.loads((tmp_path/"resident.routes").read_text()))=={"v2","technical"}


@pytest.mark.parametrize("status",[429,503,"timeout"])
def test_error_never_replays_and_reserves_the_group(tmp_path,monkeypatch,status):
    monkeypatch.setattr(svc.c,"STATE",tmp_path)
    ticks=[100.]
    monkeypatch.setattr(svc,"time",SimpleNamespace(monotonic=lambda:ticks[0]))
    def read_response():
        ticks[0]+=1.35
        if status=="timeout":
            raise TimeoutError
        return SimpleNamespace(status=status)
    with real_access.scheduled_reads(lambda p:svc.before_read(p,lambda:None)), patch(
            "mcp_server.real_access.dotenv_values",return_value=dict.fromkeys(["WEB_USERNAME","WEB_PASSWORD"],"x")), patch(
            "mcp_server.real_access.http.client.HTTPConnection") as connection:
        conn=connection.return_value
        conn.getresponse.side_effect=read_response
        with pytest.raises(RuntimeError):
            real_access.P0RealAccess()._read_web("/api/mcp/v3/research")
        assert conn.request.call_count==1 and conn.close.call_count==1
        assert json.loads((tmp_path/"resident.routes").read_text())=={"v2":ticks[0]}


@pytest.mark.parametrize("change",["none","revoke","replace","lock","remove_scope"])
def test_waiting_recipient_rechecks_original_grant(env,local,monkeypatch,change):
    env.grant({"market"})
    # The original single-client fixture supplies only wall time.
    monkeypatch.setattr(svc,"time",time)
    ready=Event()
    proceed=Event()
    entered=[]
    enabled=[True]
    exchange=auth.exchange
    def observe(command):
        result=exchange(command)
        if command=="current":
            ready.set()
            assert proceed.wait(4)
        return result
    monkeypatch.setattr(auth,"exchange",observe)
    def second():
        with svc.ArchiveRequest({},recipient="codex").authorized("second","breadth",lambda:enabled[0]):
            entered.append("second")
    with auth.serve(local.session),ThreadPoolExecutor(max_workers=1) as pool:
        with svc.ArchiveRequest({},recipient="real").authorized("first","breadth"):
            entered.append("first")
            pending=pool.submit(second)
            assert ready.wait(3) and not pending.done()
            assert entered==["first"]
        # The waiting reader must see changes even if a new grant already exists.
        if change in ("revoke","replace"):
            assert exchange("revoke")=="ok"
        if change=="replace":
            assert len(exchange("real"))==32
        if change=="lock":
            local.epoch+=1
        if change=="remove_scope":
            enabled[0]=False
        proceed.set()
        if change=="none":
            pending.result(timeout=4)
            assert entered==["first","second"]
        else:
            with pytest.raises(ToolError):
                pending.result(timeout=4)
            assert entered==["first"]
        assert len(local.prompts)==(2 if change=="replace" else 1)


def test_queue_has_a_deadline_without_writing_or_reauthorizing(env,local,monkeypatch):
    env.grant({"market"})
    tick=[100.]
    monkeypatch.setattr(svc,"time",SimpleNamespace(
        monotonic=lambda:tick[0],sleep=lambda sec:tick.__setitem__(0,tick[0]+sec)))
    with auth.serve(local.session),(local.root/"resident.request.lock").open("a") as lock:
        assert not svc.c.locked(lock)
        with pytest.raises(ToolError,match="串行"):
            with svc.ArchiveRequest({},recipient="codex").authorized("second","breadth"):
                pytest.fail("contention must not send a request")
    assert tick[0]==pytest.approx(100+svc.QUEUE_SECONDS)
    assert not local.prompts and not (local.root/"resident.routes").exists()
