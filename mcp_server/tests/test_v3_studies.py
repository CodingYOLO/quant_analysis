"""Isolated owner sessions for registered tools. No network or keychain."""
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import real_server, v3_research_contract as wire
from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_dual_research import answer, grant, names, listed
from mcp_server.tests.test_financial_tools import env
from mcp_server.tests.test_owner_session import local, tmp_path
from mcp_server.tests.test_v2_tools import body
from mcp_server.tunnel import real_agent, owner_session as auth, real_service as svc


def sample(args, scope):
    data = dict(id=wire.identifier(args,"20261218"),total=1,covered=1,missing=[],
                tables=dict(curve=[["1030",12,10,4,20]]),private="SECRET")
    return body("research",scope,data)


@pytest.mark.parametrize("native",[True,False])
@pytest.mark.parametrize("mode",["grant","revoked","tamper","legacy","ungranted"])
def test_dual_study(native,mode,env,local,monkeypatch):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    support = wire.GRANTS["market"]
    permit = (lambda scopes:grant(local.root,scopes)) if native else env.grant
    permit(support-{"v31_market"} if mode=="ungranted" else support)
    api = P0RealAccess() if native else env.api
    calls = []
    def read(path,*,selection):
        assert path==wire.PATH and selection==dict(kind="market",bucket="1030",with_mainline=False)
        calls.append(path)
        if mode=="revoked":
            permit(support-{"v31_market"})
        raw = sample(selection,support)
        if mode=="tamper":
            raw["result"]["tables"]["bars"] = [["PRIVATE"]]
        return raw
    api._read_web=read
    with auth.serve(local.session):
        server=(real_server.build_real_server(api if mode!="legacy" else object()) if native
                else svc.build_service(resident=mode!="legacy"))
        tool="research_market_history"
        if mode in ("ungranted","legacy"):
            assert tool not in names(server)
            return
        assert listed(server,tool).annotations.read_only_hint
        if mode=="grant":
            r=answer(server,tool,bucket="1030")
            assert r["available"] and r["tables"]["curve"]["rows"][0][4]==20 and "SECRET" not in str(r)
        else:
            with pytest.raises(ToolError):
                answer(server,tool,bucket="1030")
        assert calls==[wire.PATH]
        assert svc.site_window(wire.PATH)==("v2",5)


@pytest.mark.parametrize("native",[True,False])
def test_all_study_schemas_and_no_promotion(native,env,local,monkeypatch):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    supported = set.union(*wire.GRANTS.values())
    permit = (lambda scopes:grant(local.root,scopes)) if native else env.grant
    permit(supported)
    with auth.serve(local.session):
        server = real_server.build_real_server(P0RealAccess()) if native else svc.build_service(resident=True)
        for name,kinds in wire.TOOLS.items():
            tool = listed(server,name)
            assert tool.input_schema["properties"]["kind"]["enum"]==list(kinds)
            assert not tool.input_schema["additionalProperties"]
        permit(supported-{"v31_concept","v32_etf"})
        assert listed(server,"research_sectors").input_schema["properties"]["kind"]["enum"]==["industry"]
        assert listed(server,"research_price_history").input_schema["properties"]["kind"]["enum"]==["stock","index"]
        with pytest.raises(ToolError):
            answer(server,"research_sectors",kind="concept")
        assert not local.prompts


@pytest.mark.parametrize("native",[True,False])
@pytest.mark.parametrize("kind",["industry","concept","stock","index","etf"])
def test_other_studies_run_on_each_recipient(native,kind,env,local,monkeypatch):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    grant_scope = wire.GRANTS[kind]
    (grant(local.root,grant_scope) if native else env.grant(grant_scope))
    api = P0RealAccess() if native else env.api
    name = next(t for t,kinds in wire.TOOLS.items() if kind in kinds)
    params = {"kind":kind}
    day = "20261218"
    if kind in ("industry","concept"):
        tables = dict(windows=[[5,2,1,1,0]],sectors=[],path=[])
    else:
        code = {"stock":"600001.SH","etf":"510300.SH","index":"000300.SH"}[kind]
        params["code"] = code
        symbol = wire.REFERENCES.get(code,code)
        tables = dict(returns=[[symbol,day,1,None,None,None]],
                      periods=[[symbol,"D",1,day,10,None,None,False]],
                      bars=[[symbol,"D",day,10,10,10,10,100]+[None]*17])
        if kind=="etf":
            tables["fund"]=[[code,symbol,None,None,None]]
    def receive(path,*,selection):
        assert path==wire.PATH and selection==wire.normalize(name,params)
        data = dict(id=wire.identifier(selection,day),covered=2,total=2,missing=[],tables=tables)
        return body("research",grant_scope,data)
    api._read_web=receive
    with auth.serve(local.session):
        server=real_server.build_real_server(api) if native else svc.build_service(resident=True)
        r = answer(server,name,**params)
        assert r["sample"]==2 and set(r["tables"])==set(tables)
        assert len(local.prompts)==1
