"""Offline fixtures for joins. Never call the site or read a genuine owner session."""
import asyncio

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import real_server, v3_scenes
from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_dual_research import grant, answer, SYMBOL
from mcp_server.tests.test_financial_tools import env
from mcp_server.tests.test_owner_session import local, tmp_path
from mcp_server.tests.test_v2_tools import body
from mcp_server.tests.test_v2_evidence import daily
from mcp_server.tunnel import real_agent, owner_session as auth, real_service as svc


@pytest.mark.parametrize("native",[True,False])
@pytest.mark.parametrize("mode",["ok","before","after","invalid","old"])
def test_optional_daily_join_inherits_no_rights(env,local,monkeypatch,native,mode):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    permit=(lambda s:grant(local.root,s)) if native else env.grant
    scopes={"v2_chips","daily_bars"}
    permit(scopes)
    api=P0RealAccess() if native else env.api
    calls=[]
    def read(path):
        calls.append(path)
        assert path=="/api/mcp/v2/study?code=600001.SH&parts=chips"
        if mode=="before":
            permit({"v2_chips"})
        return body("study",{"v2_chips"},dict(symbol=SYMBOL,
            modified_at={"chips":"2026-12-18T17:00:00+08:00"},
            parts={"chips":dict(available=True,date="20261218",p15=9,median=10,p85=11,
                avg=10,winner=51,price_vs_avg_pct=0,position="inside",private="SECRET")}))
    def technical(code,requested):
        calls.append(code)
        assert requested=={"daily_bars"} and code==SYMBOL
        if mode=="after":
            permit({"v2_chips"})
        raw=dict(daily(),scopes=["daily_bars"],private="SECRET")
        if mode=="invalid":
            raw["trade_date"]="2026-12-17"
        return raw
    api._read_web,api.technical=read,technical
    with auth.serve(local.session):
        server=real_server.build_real_server(api) if native else svc.build_service(resident=True)
        def ask(**kw):
            return answer(server,"study_stock_structure",code=SYMBOL,parts=["chips"],**kw)
        def schema():
            return next(t for t in asyncio.run(server.list_tools())
                        if t.name=="study_stock_structure").input_schema["properties"]
        assert "with_bars" in schema()
        for reject in [1, "true", None]:
            with pytest.raises(ToolError):
                ask(with_bars=reject)
        assert not calls
        if mode=="old":
            assert "joint" not in ask() and len(calls)==1
            return
        if mode in ("before","after"):
            with pytest.raises(ToolError):
                ask(with_bars=True)
            assert len(calls)==(1 if mode=="before" else 2)
            assert "with_bars" not in schema()
            with pytest.raises(ToolError):
                ask(with_bars=True)
            return
        data=ask(with_bars=True)
        assert len(local.prompts)==1 and len(calls)==2 and "SECRET" not in str(data)
        joint=data["joint"]
        if mode=="invalid":
            assert not joint["available"] and "daily" not in joint and data["available"]
        else:
            assert joint["available"] and len(joint["daily"]["bars"])==10
            assert joint["evidence"]["signed_efficiency"]==1 and "indicators" not in joint["daily"]


def test_tail_requires_same_cohort_and_window():
    raw=dict(base_at="14:25",pairs=5,groups=1,as_of="15:00",
             counts=dict(improved=1,deteriorated=0))
    sector=dict(as_of="15:00",rankings={"industry_strength":[dict(industry="乙",up_ratio=.6)]},
                rotation=dict(base_at="14:25",pairs=5,groups=1,decreases=[],
                              increases=[dict(industry="甲",end_yi=-1,delta_yi=2)]))
    assert v3_scenes._tail(raw,sector)["leaders"][0]["end_positive"] is None
    for key,value in (("pairs",4),("groups",2),("base_at","14:26"),("as_of","15:01")):
        with pytest.raises(ValueError):
            v3_scenes._tail(dict(raw,**{key:value}),sector)


def test_market_population_and_etf_price_comparison():
    count=dict(up_inflow=3,up_nonpositive=4,nonup_inflow=1,nonup_nonpositive=9)
    parts=dict(indices=dict(available=True,series={"a":dict(pct1=1)}),
               themes=dict(available=True,today_counts=count))
    view=v3_scenes._context(dict(parts=parts),dict(net_advances=-5))
    assert view["index_vs_net_advances"]["a"]=="opposite"
    assert view["chart"]["values"]==[[3,4],[1,9]]
    rows=[dict(symbol=code,available=True,pct_chg=x,as_of="2026-12-18T10:00:00+08:00")
          for code,x in (("510300.SH",1),("588000.SH",-1),("600001.SH",9))]
    assert v3_scenes.etfs(dict(rows=rows))["etf_comparison"]["spread_pp"]==2
    rows[1]["as_of"]="2026-12-18T10:00:11+08:00"
    assert not v3_scenes.etfs(dict(rows=rows))["etf_comparison"]["comparable"]
