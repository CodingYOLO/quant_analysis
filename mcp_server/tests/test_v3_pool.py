"""Synthetic contract checks for both entry points. No production traffic or user credentials."""
from unittest.mock import patch
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import real_server, v2_tools, v3_pool_contract as pool
from mcp_server.real_access import P0RealAccess, scheduled_reads
from mcp_server.tests.test_dual_research import grant, answer, listed
from mcp_server.tests.test_financial_tools import env
from mcp_server.tests.test_owner_session import local, tmp_path
from mcp_server.tests.test_v2_tools import body
from mcp_server.tunnel import real_agent, owner_session as auth, real_service as svc

TOOL="screen_v45"


@pytest.mark.parametrize("native",[True,False])
@pytest.mark.parametrize("mode",["enabled","revoked","legacy","tamper"])
def test_private_grants_and_bounded_comparison(native,mode,env,local,monkeypatch):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    permit=(lambda s:grant(local.root,s)) if native else env.grant
    old=pool.GRANTS-{"v3_pool"}
    permit(old if mode=="legacy" else pool.GRANTS)
    api=P0RealAccess() if native else env.api
    visits=[]
    symbols=[f"600{i:03d}.SH" for i in range(100)]
    def read(path,*,selection):
        visits.append(path)
        assert path==pool.PATH and selection["symbols"]==symbols
        if mode=="revoked":
            permit(old)
        data=dict(keys=[],order="rps120",columns=list(pool.BASE),factor_rows=5555,
                  revision="a"*24,resolved=symbols,private="SECRET",
                  rows=[[s,"合成","测试",[14,12,11,i,1],[],""] for i,s in enumerate(symbols)])
        data["request_id"]=pool.fingerprint(selection,"20261218",data["revision"])
        if mode=="tamper":
            data["rows"][0][3].append(303)
        return body("pool",pool.GRANTS,data)
    api._read_web=read
    with auth.serve(local.session):
        server=real_server.build_real_server(api) if native else svc.build_service(resident=True)
        props=listed(server,TOOL).input_schema["properties"]
        assert ("symbols" in props)==(mode!="legacy")
        if mode=="enabled":
            r=answer(server,TOOL,symbols=symbols,limit=100)
            assert r["matched"]==len(r["candidates"])==100
            assert r["candidates"][0]["code"]==symbols[-1] and "SECRET" not in str(r)
        else:
            with pytest.raises(ToolError):
                answer(server,TOOL,symbols=symbols,limit=100)
        assert len(visits)==(0 if mode=="legacy" else 1)
        if mode=="revoked":
            assert "symbols" not in listed(server,TOOL).input_schema["properties"]


@pytest.mark.parametrize("params",[
    dict(symbols=[]),dict(symbols=["600000"]*101),dict(symbols=["https://invalid/"]),
    dict(symbols=["600000"],fields=["secret"]),dict(symbols=["600000"],sort_by="account"),
    dict(symbols=["600000"],limit=True),dict(symbols=["600000"],ascending=1),
    dict(symbols=["600000"],limit=101),dict(symbols=["600000"],with_quotes=True),
    dict(keys=["above_ma20"],limit=10),dict(symbols=None),dict(symbols=["600000"],cursor="1.invalid"),
    dict(symbols=["600000"],filters=["pe_ttm:gt:nan"]),dict(symbols=["600000"],path="/other"),
])
def test_malformed_pool_never_degrades_to_global_scan(params):
    with pytest.raises(ToolError):
        v2_tools.validate(TOOL,params,pool.GRANTS|{"quotes"})


def test_private_universe_does_not_enter_route_or_scheduler():
    access=P0RealAccess()
    _,args,_,path=v2_tools.validate(TOOL,dict(symbols=["600000","贵州茅台"]),pool.GRANTS)
    seen=[]
    assert svc.site_window(path)==svc.site_window("/api/mcp/v2/scan")
    with scheduled_reads(seen.append), patch("mcp_server.real_access.dotenv_values",
            return_value=dict(WEB_USERNAME="test",WEB_PASSWORD="dummy")), patch(
            "mcp_server.real_access.http.client.HTTPConnection") as connection:
        response=connection.return_value.getresponse.return_value
        response.status=200
        response.read.return_value=b"{}"
        access._read_web(path,selection=args)
        call=connection.return_value.request.call_args
        assert call.args==("GET",pool.PATH) and seen==[pool.PATH]
        assert pool.decode(call.kwargs["headers"][pool.HEADER])==args
        with pytest.raises(ValueError):
            access._read_web("/api/mcp/status",selection=args)
        assert connection.call_count==1
