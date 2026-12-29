"""Synthetic packets and in-process transport. Exercise each separate recipient without sockets."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace
import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import theme_contract as wire
from mcp_server.tests.test_batch_output import NOW, envelope
from mcp_server.tunnel import financial_tools as tools


def packet(stocks=False):
    t = NOW.timestamp()
    row = dict(theme="合成样本", n=8, mapped=9, up=7, hot=1, limits=0, limit_n=6,
               avg=3, median=2, rest=1, ref=None, ref_n=0, paired_avg=None, excess=None, rank=1, gain_rank=1,
               related=[], windows={}, stage="待积累")
    body = envelope()
    body["selection"] = wire.selection(dict(with_stocks=stocks))
    body["focus"] = dict(week=NOW.strftime("%GW%V"), sample=100, eligible=1, total=1,
                         oldest=t-30, newest=t-1, rows=[row], factor_day=None, factor_at=None,
                         maps={"ths_concept_members": NOW.replace(hour=9).isoformat()})
    if stocks:
        row["stocks"] = dict(core=[],retests=[],leaders=[dict(name="合成", code="600001.SH",
            price=10, ma20=None, rps=None, ts=t-2, pct=2)])
    return body


@pytest.mark.parametrize("bad",[
    dict(n=1),dict(up=9),dict(hot=8),dict(limits=7),dict(related=["<tag>"]),
    dict(theme="无效\n"),dict(median=float("nan")),dict(rest=6),dict(stage="扩散"),
    dict(windows={"5":dict(n=7,seconds=42,breadth=7,change=1)}),
    dict(extra="raw-list"),dict(stocks={}),dict(gain_rank=0)])
def test_rejects_malformed_snapshot(bad):
    b=packet()
    b["focus"]["factor_day"]="20261218"
    b["focus"]["factor_at"]="2026-12-18T16:00:00+08:00"
    wire.project(b,b["selection"],NOW)
    b["focus"]["rows"][0].update(bad)
    with pytest.raises(ValueError):
        wire.project(b,b["selection"],NOW)


@pytest.mark.parametrize("local",[True,False])
def test_separate_recipient_registration_and_revocation(monkeypatch,local):
    read=[]
    active=set(wire.BASE)
    def transport(path):
        read.append(path)
        p=packet("stocks=1" in path)
        return p
    fake=SimpleNamespace(_read_web=transport)
    @contextmanager
    def website():
        yield fake
    @contextmanager
    def authorized(name,purpose,allowed):
        assert name==wire.TOOL and purpose=="sector" and allowed()
        yield None
        if not allowed():
            raise PermissionError
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return NOW.astimezone(tz)
    monkeypatch.setattr(tools,"datetime",Clock)
    monkeypatch.setattr(tools,"website",website)
    monkeypatch.setattr(tools,"permissions" if not local else "codex_permissions",lambda:frozenset(active))
    guard=SimpleNamespace(recipient="codex" if local else "real",authorized=authorized,recheck=lambda:None)
    def create():
        return tools.build(guard,codex_access=fake if local else None)
    def exposed(server):
        return {t.name:t.input_schema["properties"] for t in asyncio.run(server.list_tools())}
    def call(server,**kwargs):
        return str(asyncio.run(server.call_tool(wire.TOOL,kwargs)))
    s=create()
    assert "with_stocks" not in exposed(s)[wire.TOOL]
    with pytest.raises(ToolError):
        call(s,with_stocks=True)
    with pytest.raises(ToolError):
        call(s,theme="../bad?token")
    assert not read
    assert "合成样本" in call(s)
    assert read==[wire.path({})]
    active.update(wire.DETAIL)
    assert "with_stocks" not in exposed(s)[wire.TOOL]
    s=create()
    assert "with_stocks" in exposed(s)[wire.TOOL]
    assert "600001.SH" in call(s,with_stocks=True)
    active.remove("theme_stocks")
    with pytest.raises(ToolError):
        call(s,with_stocks=True)
    active.remove("theme_focus")
    assert wire.TOOL not in exposed(s)
    guard.recipient=None
    active.update(wire.DETAIL)
    assert wire.TOOL not in exposed(create())


def test_provisional_unknowns_and_stale_inputs():
    p=packet(True)
    p["focus"]["rows"][0]["ref"]=p["focus"]["rows"][0]["excess"]=None
    for key, value in [("oldest",NOW.timestamp()-301),("week","2001W01"),("newest",NOW.timestamp()-16)]:
        x=deepcopy(p)
        x["focus"][key]=value
        with pytest.raises(ValueError):
            wire.project(x,x["selection"],NOW)
    row=p["focus"]["rows"][0]["stocks"]["leaders"][0]
    row["code"]="302001.SZ"
    with pytest.raises(ValueError):
        wire.project(p,p["selection"],NOW)
