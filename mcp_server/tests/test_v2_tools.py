"""Offline synthetic receiver and permission tests. No Mac keychain, network or site."""
import asyncio
from datetime import timedelta

from mcp.server.mcpserver.exceptions import ToolError
import pytest

from mcp_server import real_server, v2_tools, v2_request as rules
from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_dual_research import answer, grant, names
from mcp_server.tests.test_financial_tools import env, NOW
from mcp_server.tests.test_owner_session import tmp_path, local
from mcp_server.tunnel import real_agent, owner_session as auth, real_service as svc

SCAN={"screen_count","screen_candidates","v2_screen"}


def body(kind, required, payload):
    return dict(data_kind="REAL",kind=kind,source=rules.SOURCE,live=False,
                trade_date="2026-12-18",required_day="20261218",actual_day="20261218",
                generated_at="2026-12-18T15:00:10+08:00",query_time=NOW.isoformat(),
                today_open=True,required=sorted(required),result=payload,private="SECRET")


def test_private_session_opens_subset_and_revokes_both_sides(env,local,monkeypatch):
    grant(local.root,SCAN)
    env.grant({"v2_tail","close_flow","close_industry"})
    provider=P0RealAccess()
    monkeypatch.setattr(real_agent,"check",lambda _: None)
    paths=[]
    def scan(path):
        paths.append(path)
        return body("scan",SCAN,dict(version="v45",keys=[],custom=[dict(col="pe_ttm",op="gt",val=0)],
            preset="",industry="MOCK",order="rps120",factor_rows=4000,scope_rows=8,complete_rows=7,
            matched=1,funnel=[1],candidates=["600001.SH"],private="SECRET"))
    def tail(path):
        paths.append(path)
        return body("tail",{"v2_tail","close_flow","close_industry"},
            dict(base_at="2026-12-18T14:26:00+08:00",as_of="2026-12-18T15:00:10+08:00",pairs=10,
                groups=2,counts=dict(improved=1,deteriorated=0,unchanged=1,still_negative=1,
                ended_zero=0,positive_from_zero=0,positive_from_negative=0,positive_from_positive=0),
                counterexample=dict(industry="MOCK",start_yi=-2,end_yi=-1,delta_yi=1,n=5,private="SECRET")))
    provider._read_web=scan
    env.api._read_web=tail
    with auth.serve(local.session):
        chat=svc.build_service(resident=True)
        local_server=real_server.build_real_server(provider)
        assert names(chat)&v2_tools.TOOLS.keys()=={"get_tail_distribution"}
        assert names(local_server)&v2_tools.TOOLS.keys()=={"screen_v45"}
        assert {t["name"] for t in answer(local_server,"get_data_capabilities")["enabled_tools"]}==names(local_server)
        r=answer(local_server,"screen_v45",industry="MOCK",filters=["pe_ttm:gt:0"])
        assert r["matched"]==1 and "SECRET" not in str(r)
        env.now+=timedelta(seconds=6)
        v=answer(chat,"get_tail_distribution")
        assert v["counts"]["still_negative"]==1 and "SECRET" not in str(v)
        assert len(local.prompts)==1 and paths[1]=="/api/mcp/v2/tail"
        assert paths[0].startswith("/api/mcp/v2/scan?")
        grant(local.root,{"screen_count","screen_candidates"},"enabled")
        assert "screen_v45" not in names(local_server)
        for target in chat,local_server:
            with pytest.raises(ToolError):
                answer(target,"screen_v45",keys=["above_ma20"])
        assert len(paths)==2


def test_absent_parent_and_legacy_are_denied(env):
    env.grant({"v2_screen","v2_tail","v2_periods","v2_volume"})
    assert not names(svc.build_service(resident=True))&v2_tools.TOOLS.keys()
    env.grant(SCAN)
    assert not names(svc.build_service())&v2_tools.TOOLS.keys()


def test_select_only_enabled_study_parts(env):
    env.grant({"v2_periods","daily_indicators","v2_flows"})
    channel=svc.build_service(resident=True)
    def available():
        tool=next(t for t in asyncio.run(channel.list_tools()) if t.name=="study_stock_structure")
        return tool.input_schema["properties"]["parts"]["items"]["enum"]
    assert available()==["periods","flows"]
    env.grant({"v2_flows","v2_chips"})
    assert available()==["flows"]
    for parts in (["periods"],["chips"],["flows","chips"],["flows","flows"]):
        with pytest.raises(ToolError):
            answer(channel,"study_stock_structure",code="600001.SH",parts=parts)
    assert not env.draws


@pytest.mark.parametrize("kwargs",[
    {"keys":["unknown"]},{"keys":["above_ma20"]*2},{"keys":"above_ma20"},
    {"filters":["pe_ttm:gt:NaN"]},{"filters":["path:gt:1"]},{"filters":["pe_ttm:gt:1"]*7},
    {"preset":"accum","keys":["above_ma20"]},{"preset":"absent"},
    {"preset":"accum","industry":"甲&x=1"},{"keys":["above_ma20"],"url":"private"},{}])
def test_bad_screen_input_never_reaches_owner_or_site(env,kwargs):
    env.grant(SCAN)
    with pytest.raises(ToolError):
        answer(svc.build_service(resident=True),"screen_v45",**kwargs)
    assert not env.draws and not env.approvals


def test_study_and_turnover_do_not_project_raw_cache_or_support_fake_prices(env,local,monkeypatch):
    provider=P0RealAccess()
    selected={"v2_volume","last_breadth","v2_chips","v2_rotation","close_industry"}
    grant(local.root,selected)
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    paths=[]
    def read(path):
        paths.append(path)
        if path.endswith("/volume"):
            dates=["20261211","20261214","20261215","20261216","20261217","20261218"]
            return body("volume",{"v2_volume","last_breadth"},
                dict(days=[dict(day=d,included=4000,amount_yi=i+1,account="SECRET") for i,d in enumerate(dates)]))
        if path.endswith("/rotation"):
            def day(date):
                return dict(day=date.replace("-",""),sample=date+"T15:00:10+08:00",
                    leaders=[dict(industry=f"MOCK{i}",n=5,avg_pct=5-i,up_ratio=.6,coverage_ratio=.9,
                        private="SECRET") for i in range(5)])
            return body("rotation",{"v2_rotation","close_industry"},
                dict(sessions=[day("2026-12-17"),day("2026-12-18")]))
        assert path=="/api/mcp/v2/study?code=600001.SH&parts=chips"
        return body("study",{"v2_chips"},
                    dict(symbol="600001.SH",modified_at={"chips":"2026-12-18T17:00:00+08:00"},
                        parts={"chips":dict(available=True,date="20261218",p15=9,median=10,p85=11,
                            avg=10,winner=0,price_vs_avg_pct=-15,position="below",private="SECRET")}))
    provider._read_web=read
    with auth.serve(local.session):
        server=real_server.build_real_server(provider)
        a=answer(server,"get_closed_turnover")
        env.now+=timedelta(seconds=6)
        b=answer(server,"compare_closed_industries")
        env.now+=timedelta(seconds=6)
        c=answer(server,"study_stock_structure",code="600001.SH",parts=["chips"])
        assert a["ratio_to_prior5"]==2 and len(b["retained"])==5 and c["parts"]["chips"]["winner"]==0
        assert "SECRET" not in str([a,b,c]) and len(paths)==3 and len(local.prompts)==1
        with pytest.raises(ToolError):
            answer(server,"study_stock_structure",code="510300.SH",parts=["chips"])
        assert len(paths)==3
