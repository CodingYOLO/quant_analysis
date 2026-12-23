"""Owner-session contracts. No live connections, credentials, or macOS prompts."""
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import real_server
from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_dual_research import grant, sample, SYMBOL, answer, names
from mcp_server.tests.test_financial_tools import env
from mcp_server.tunnel import real_agent, owner_session as auth, real_service as svc


@pytest.fixture
def tmp_path():
    # macOS caps sun_path at 104 bytes. Use a short private path even under pytest.
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        yield Path(directory).resolve()


@pytest.fixture
def local(env, monkeypatch, tmp_path):
    root = tmp_path
    state = SimpleNamespace(epoch=1, prompts=[], now=0, wall=0, allowed=True, root=root)
    def confirm(side, minutes):
        state.prompts.append((side, minutes))
        return state.allowed
    def probe():
        if state.epoch == "error":
            raise OSError
        return state.epoch
    state.session = auth.Session(probe, confirm)
    state.call = state.session.handle
    monkeypatch.setattr(auth, "time", SimpleNamespace(
        monotonic=lambda: state.now, time=lambda: state.wall))
    yield state


@pytest.mark.parametrize("minutes", auth.DURATIONS)
def test_fixed_expiry_and_duration_change(local, minutes):
    call = local.call
    assert call("status") == "status 480 0"
    assert call("duration " + str(minutes)) == "ok"
    ticket = call("real")
    local.now = minutes*60 - 1
    assert call("codex") == ticket
    assert call("status") == f"status {minutes} 1"
    local.now += 1
    assert call("check " + ticket) == "denied"
    assert call("current") == "denied"
    assert call("codex") != ticket
    assert local.prompts == [("real", minutes), ("codex", minutes)]
    assert call("duration 60") == "ok" and call("current") == "denied"
    assert auth.duration() == 60 and call("duration 90") == "denied"
    assert all(ticket.encode() not in f.read_bytes() for f in local.root.iterdir())


def test_lock_logout_sleep_unobserved_lock_cycle_and_clock_jump(local):
    call = local.call
    ticket = call("codex")
    local.epoch = None
    assert call("real") == "locked"
    local.epoch = 2
    assert call("check " + ticket) == "denied"
    ticket = call("real")
    local.epoch = 4  # lock + unlock or helper replacement without a request between
    assert call("check " + ticket) == "denied"
    call("real")
    local.wall = 28800
    assert call("current") == "denied"
    call("codex")
    local.wall -= 1
    assert call("current") == "denied"
    call("real")
    local.epoch = "error"
    with pytest.raises(OSError):
        call("real")
    local.epoch = 4
    assert call("current") == "denied"
    assert len(local.prompts) == 5


def test_no_persistence_or_reuse_on_restart_grants_change_or_denial(env, local):
    with auth.serve(local.session):
        assert auth.endpoint().stat().st_mode & 0o777 == 0o600
        ticket = auth.exchange("real")
        assert auth.exchange("codex") == ticket
        env.grant({"market"})
        assert auth.exchange("check " + ticket) == "denied"
        local.allowed = False
        assert auth.exchange("real") == "denied"
        assert auth.exchange("current") == "denied"
        local.allowed = True
        new = auth.exchange("codex")
        assert new != ticket
    with pytest.raises(OSError):
        auth.exchange("current")
    with auth.serve(auth.Session(lambda: 1, lambda *a: False)):
        assert auth.exchange("check " + new) == "denied"
        assert auth.exchange("status") == "status 480 0"


def test_revoke_while_authentication_pending(local):
    entered, finish = threading.Event(), threading.Event()
    def prompt(*args):
        entered.set()
        return finish.wait(timeout=3)
    local.session.confirm = prompt
    replies = []
    with auth.serve(local.session):
        worker = threading.Thread(target=lambda: replies.append(auth.exchange("codex")))
        worker.start()
        assert entered.wait(timeout=2)
        assert auth.exchange("real") == "denied"
        real_agent.main("revoke")
        finish.set()
        worker.join(timeout=3)
        assert replies == ["denied"] and auth.exchange("current") == "denied"


def test_serial_tools_two_clients_one_prompt_no_global_quota_or_scope_union(env, local, monkeypatch):
    env.grant({"market"})
    grant(local.root, {"screen_count"})
    monkeypatch.setattr(real_agent, "check", lambda _: None)
    provider = P0RealAccess()
    provider.stock_quote = lambda _: sample()
    provider.screen = env.api.screen
    waits = []
    def delay(seconds):
        local.now += seconds
        waits.append(seconds)
    svc.time.time = lambda: env.now.timestamp() + local.now
    svc.time.sleep = delay
    with auth.serve(local.session):
        chat, desktop = svc.build_service(resident=True), real_server.build_real_server(provider)
        assert "只读授权会话" in desktop.instructions and "只读授权会话" in chat.instructions
        assert "screen_cached_stocks" not in names(chat)
        assert "get_market_overview" not in names(desktop)
        assert not local.prompts
        assert answer(desktop,"get_real_stock_snapshot",code=SYMBOL)["available"]
        assert answer(chat,"get_market_overview")["available"]
        assert answer(desktop,"screen_cached_stocks",keys=["ma20_up"])["count"] == 57
        assert not waits and local.prompts == [("codex", 480)]
        with pytest.raises(ToolError):
            answer(chat,"screen_cached_stocks",keys=["ma20_up"])
        for _ in range(8):
            assert answer(svc.build_service(resident=True), "get_market_overview")["available"]
        assert answer(desktop,"screen_cached_stocks",keys=["ma20_up"])["count"] == 57
        assert not waits
        assert len(local.prompts) == 1
        local.now += 301
        real_agent.main("duration 30")
        assert answer(chat, "get_market_overview")["available"]
        assert local.prompts[-1] == ("real", 30)
        assert len(local.prompts) == 2


@pytest.mark.parametrize("stage", ["prompt","before_second","before_return"])
def test_revoke_during_prompt_joint_read_and_before_output(env, local, stage):
    env.grant({"market","research","overview_context"})
    events = []
    def step(name, action):
        def run(*args):
            events.append(name)
            if stage == name:
                real_agent.main("revoke")
            return action(*args)
        return run
    local.session.confirm = step("prompt", local.session.confirm)
    env.api.market = step("before_second", env.api.market)
    env.api.research = step("before_return", env.api.research)
    with auth.serve(local.session):
        with pytest.raises(ToolError):
            answer(svc.build_service(resident=True),"get_market_overview")
        assert events[-1] == stage
        assert auth.exchange("current") == "denied"


def test_invalid_preferences_and_missing_broker_fail_closed(env, local):
    env.grant({"market"})
    with pytest.raises(ToolError):
        answer(svc.build_service(resident=True),"get_market_overview")
    assert not env.draws and not env.approvals
    auth.set_duration(60)
    path = local.root/"session.minutes"
    path.chmod(0o644)
    with pytest.raises(auth.c.Failure):
        local.call("real")
    assert not local.prompts
