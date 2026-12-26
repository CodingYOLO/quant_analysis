"""Receiver tests in isolated copies. No saved settings or real credentials."""
from copy import deepcopy

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from mcp_server import real_server, v3_signal_contract as wire
from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_dual_research import answer, grant, names, listed
from mcp_server.tests.test_financial_tools import env, NOW
from mcp_server.tests.test_owner_session import local, tmp_path
from mcp_server.tests.test_v2_tools import body
from mcp_server.tunnel import real_agent, owner_session as auth, real_service as svc


def sample(args):
    stamp = "2026-12-18T15:00:10+08:00"
    rev = "7"*24
    data = dict(id=wire.tag(args,"20261218",rev),revision=rev,universe=5000,unknown=0,
        rows=[["600001.SH","测试","行业",[10]+[None]*(len(wire.METRICS)-1),"?"*len(wire.CHECKS),
               "?"*len(wire.SCORE),[None]*len(wire.DEPTH)]],resolved=["600001.SH"],matched=1,
        times={"tushare_daily":stamp,"factor_table":stamp}, secret="PRIVATE")
    return body("signals",wire.CLOSED,data)


@pytest.mark.parametrize("native",[True,False])
@pytest.mark.parametrize("mode",["open","disabled","revoke","tamper","wrong_day","unapproved"])
def test_signals(native,mode,env,local,monkeypatch):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    permit = (lambda scopes:grant(local.root,scopes)) if native else env.grant
    grants = wire.CLOSED | wire.LIVE
    permit(grants - ({"v33_diagnose","v34_intraday"} if mode=="disabled" else set()))
    api = P0RealAccess() if native else env.api
    calls = []

    def read(path,*,selection):
        assert path==wire.PATH
        calls.append(path)
        if mode=="revoke":
            permit(grants-{"v2_chips"})
        val=sample(selection)
        if mode=="tamper":
            val["result"]["rows"][0][3].append("PRIVATE")
        if mode=="wrong_day":
            val["actual_day"]="20261217"
        return val

    api._read_web=read
    with auth.serve(local.session):
        srv=real_server.build_real_server(api) if native else svc.build_service(resident=True)
        if mode=="disabled":
            assert not wire.TOOLS.keys() & names(srv)
            return
        for tool in wire.TOOLS:
            assert listed(srv,tool).annotations.read_only_hint
        if mode=="open":
            result=answer(srv,"research_candidates",symbols=["600001.SH"])
            assert result["unique"]==1 and "PRIVATE" not in str(result)
        else:
            with pytest.raises(ToolError):
                answer(srv,"research_candidates",symbols=["600001.SH"],**({"url":"x"} if mode=="unapproved" else {}))
        assert calls==([] if mode=="unapproved" else [wire.PATH])
        assert svc.site_window(wire.PATH)==("v2",5)


@pytest.mark.parametrize("bad",[{"symbols":[]},{"limit":True},{"cursor":"2.abc"},{"strategy":"custom"},
                                {"symbols":["foo/../../bar"]},{"sort_by":"password"},{"symbols":["600001"]*101}])
def test_selection(bad):
    with pytest.raises(ValueError):
        wire.normalize("research_candidates",dict({"symbols":["600001"]},**bad))


def test_unbound_identity_and_wrong_alias():
    req=wire.normalize("research_candidates",{"symbols":["600001"]})
    assert wire.decode(wire.encode(req))==req
    for field, value in (("matched",2),("resolved",["600002.SH"]),("id","x")):
        raw=deepcopy(sample(req))
        raw["result"][field]=value
        with pytest.raises(ValueError):
            wire.project(raw,req,NOW)



@pytest.mark.parametrize("native",[True,False])
def test_live_dispatch_across_both_channels(native,env,local,monkeypatch):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    permit=(lambda scopes:grant(local.root,scopes)) if native else env.grant
    permit(wire.LIVE)
    api=P0RealAccess() if native else env.api

    def read(path,*,selection):
        assert path==wire.PATH
        ts=NOW.timestamp()
        data=dict(symbols=selection["symbols"],ts=[ts],observed=1,valid=1,paired=1,market=[[1,0,1,1]],
                  modified=None,distribution=[[0,0,0,0,1,0,0]],sectors=[],rows=[[[ts,10,9.9,1e8,100,200,300],None,[None]*5,
                         "?"*len(wire.TRIGGERS),[],""]],token="PRIVATE")
        val=body("signals",wire.LIVE,data)
        val.update(live=True,generated_at=NOW.isoformat())
        return val

    api._read_web=read
    with auth.serve(local.session):
        srv=real_server.build_real_server(api) if native else svc.build_service(resident=True)
        assert "research_candidates" not in names(srv)
        reply=answer(srv,"research_intraday",symbols=["600001.SH"],minutes=15)
        assert reply["stocks"][0]["quote"]["price"]==10 and "PRIVATE" not in str(reply)
        assert reply["live"] and not reply["stocks"][0]["window_available"]
