"""Synthetic responses only. Both private recipients still require the owner session."""
import asyncio
from datetime import timedelta

from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_server import real_server
from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_dual_research import answer, grant, names
from mcp_server.tests.test_financial_tools import env, NOW
from mcp_server.tests.test_owner_session import tmp_path, local
from mcp_server.tests.test_v2_tools import body
from mcp_server.tunnel import real_agent, owner_session as auth, real_service as svc

NAME = "get_close_context"
CHAT = {"last_breadth", "ctx_seats"}
CODEX = {"last_breadth", "ctx_valuation", "ctx_quality", "screen_count"}


def test_scoped_context_in_both_clients(env,local,monkeypatch):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    grant(local.root,CODEX)
    env.grant(CHAT)
    provider=P0RealAccess()
    paths=[]
    def payload(**data):
        return dict(data,available=True,partition_at="2026-12-18T15:00:10+08:00",raw="SECRET")
    def local_read(path):
        paths.append(path)
        return body("context",CODEX,dict(quality={"available":False,"raw":"SECRET"},
            valuation=payload(total=5000,pe_n=3000,pb_n=4000,below_book=65,median_pe_ttm=20,median_pb=2)))
    def chat_read(path):
        paths.append(path)
        return body("context",CHAT,dict(seats=payload(with_seats=8,excluded=1,positive=3,negative=4,flat=0)))
    provider._read_web=local_read
    env.api._read_web=chat_read
    def choices(target):
        t=next(t for t in asyncio.run(target.list_tools()) if t.name==NAME)
        return t.input_schema["properties"]["parts"]["items"]["enum"]
    with auth.serve(local.session):
        chat=svc.build_service(resident=True)
        native=real_server.build_real_server(provider)
        assert choices(chat)==["seats"] and choices(native)==["valuation","quality"]
        for bad in [["valuation"],["seats","seats"],[],["seats","themes"],["../"],["indices"]]:
            with pytest.raises(ToolError):
                answer(chat,NAME,parts=bad)
        assert not paths and not local.prompts
        a=answer(native,NAME,parts=["quality","valuation"])
        env.now+=timedelta(seconds=6)
        b=answer(chat,NAME,parts=["seats"])
        assert a["parts"]["valuation"]["pe_n"]==3000 and not a["parts"]["quality"]["available"]
        assert b["parts"]["seats"]["negative"]==4 and "SECRET" not in str((a,b))
        assert paths==["/api/mcp/v2/context?parts=quality&parts=valuation","/api/mcp/v2/context?parts=seats"]
        assert len(local.prompts)==1
        env.grant({"last_breadth","ctx_indices"})
        assert NAME not in names(chat)
        grant(local.root, CODEX-{"screen_count"}, "enabled")
        assert choices(native)==["valuation"]
        with pytest.raises(ToolError):
            answer(native,NAME,parts=["quality"])
        assert len(paths)==2


def test_context_legacy_and_incomplete_permissions(env):
    for scopes in [{"ctx_seats"},{"last_breadth","ctx_quality"},{"last_breadth"}]:
        env.grant(scopes)
        assert NAME not in names(svc.build_service(resident=True))
    env.grant(CHAT)
    assert NAME not in names(svc.build_service())
