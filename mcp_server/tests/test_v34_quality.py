"""Dual-channel, isolated contracts. No real grants or external connections."""
from copy import deepcopy
import pytest
from mcp.server.mcpserver.exceptions import ToolError
from mcp_server import batch_output, real_server, v3_research_contract as wire
from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_batch_output import batch, NOW
from mcp_server.tests.test_dual_research import answer, grant, listed
from mcp_server.tests.test_financial_tools import env
from mcp_server.tests.test_owner_session import local, tmp_path
from mcp_server.tests.test_v2_tools import body
from mcp_server.tunnel import real_agent, owner_session as auth, real_service as svc


@pytest.mark.parametrize("native",[True,False])
@pytest.mark.parametrize("mode",["off","on","tamper","revoke","reference_only"])
def test_basket_recipient_isolation(native,mode,env,local,monkeypatch):
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    permit = (lambda scopes:grant(local.root,scopes)) if native else env.grant
    base=wire.GRANTS["etf"]
    scopes=base | wire.BASKET if mode in ("on","revoke") else base
    permit(scopes)
    calls=[]
    api=P0RealAccess() if native else env.api
    def receive(path,*,selection):
        calls.append(path)
        day="20261218"
        fund=selection["code"]
        i=wire.REFERENCES[fund]
        tables=dict(fund=[[fund,i,None,None,None]],returns=[[i,day,1,None,None,None]],
                    periods=[[i,"D",1,day,10,None,None,False]],bars=[[i,"D",day,10,10,10,10,100]+[None]*17])
        data=dict(id=wire.identifier(selection,day),total=1,covered=1,tables=tables,basket=[],missing=[])
        if mode=="reference_only":
            data.pop("basket")
        if mode=="revoke":
            permit(base)
        return body("research",scopes,data)
    api._read_web=receive
    with auth.serve(local.session):
        srv=real_server.build_real_server(api) if native else svc.build_service(resident=True)
        name="research_price_history"
        assert ("with_basket" in listed(srv,name).input_schema["properties"])==bool(scopes & wire.BASKET)
        opts=dict(kind="etf",code="510300.SH",with_basket=mode not in ("tamper","reference_only"))
        if mode in ("on","reference_only"):
            result=answer(srv,name,**opts)
            assert result["available"]
            if mode=="on":
                assert not result["broad_etf_basket"]["available"]
            else:
                assert "broad_etf_basket" not in result
            quality=result["etf_history_quality"]
            assert quality["basis"]=="reference_index_only" and not quality["fund_history_available"]
            assert quality["periods"]["M"]["status"]=="missing"
            assert quality["periods"]["D"]["status"]=="short_page"
            assert "ma20" in quality["periods"]["D"]["missing_at_page_end"]
        else:
            with pytest.raises(ToolError):
                answer(srv,name,**opts)
        assert calls==([] if mode=="off" else [wire.PATH])


def test_reference_latest_and_page_end_are_distinct():
    from mcp_server.v3_research_tools import etf_history_quality
    code="510300.SH"
    ref=wire.REFERENCES[code]
    values=dict(selection=dict(code=code,period="M",count=1,cursor="older"),
                sample=800,expected=810,missing=["history"],tables={
        "periods": dict(columns=wire.COLUMNS["periods"].split(),
                        rows=[[ref,"M",25,"20261130",10,9,11,True]]),
        "bars": dict(columns=wire.COLUMNS["bars"].split(),
                     rows=[[ref,"M","20261030",10,10,10,10,100]+[None]*17])})
    q=etf_history_quality(values)
    m=q["periods"]["M"]
    assert q["reference_history_gap"] and m["status"]=="page_complete"
    assert m["last"] < m["latest_closed"] and m["partial_excluded"]
    assert "ma250" in m["missing_at_page_end"]
    values["selection"]["cursor"]=""
    with pytest.raises(ValueError):
        etf_history_quality(values)


def test_etf_median_excludes_stocks_and_stale_or_skewed_quotes():
    raw=batch()
    codes=["600001.SH","510300.SH","588000.SH"]
    raw["rows"][1].update(symbol=codes[1])
    raw["rows"][1]["quote"].update(ts=NOW.timestamp()-1)
    other=deepcopy(raw["rows"][0])
    other.update(symbol=codes[2])
    other["quote"].update(price=9,pct_chg=-10)
    raw["rows"].append(other)
    got=batch_output.quotes(raw,codes,NOW)
    assert got["comparison"]["median_pct"]==10
    assert got["etf_comparison"]["vs_fund_median_pp"]=={codes[1]:15,codes[2]:-15}
    for age in (14,301):
        other["quote"]["ts"]=NOW.timestamp()-age
        etf=batch_output.quotes(raw,codes,NOW)["etf_comparison"]
        assert not etf["available"] and "by_change" not in etf


@pytest.mark.parametrize("native",[True,False])
def test_dual_legacy_and_enriched_close(native,env,local,monkeypatch):
    from mcp_server.tests.test_v3_signals import sample
    from mcp_server import v3_signal_contract as signals
    monkeypatch.setattr(real_agent,"check",lambda _:None)
    permit=(lambda scopes:grant(local.root,scopes)) if native else env.grant
    permit(signals.CLOSED)
    api=P0RealAccess() if native else env.api
    bad=False

    def receive(path,*,selection):
        assert path==signals.PATH
        value=sample(selection)
        value["result"]["supplement"]=[["600001.SH",[0,None,None,None,None],
            [[ [9,9.1,[1,8]] ],[],["20261217",9,9.3,85,.65,.4,.9,"101101101"]]]]
        if bad:
            value["result"]["supplement"][0][0]="600002.SH"
        return value

    api._read_web=receive
    with auth.serve(local.session):
        server=real_server.build_real_server(api) if native else svc.build_service(resident=True)
        result=answer(server,"research_candidates",symbols=["600001.SH"])
        entry=result["candidates"][0]
        assert entry["orders"]["continuous_days"]==0
        assert entry["pullback"]["state"]=="shrink_reclaim_watch"
        assert entry["levels_with_cost"]["support"][0]["methods"]==["MA20","成本P50"]
        bad=True
        with pytest.raises(ToolError):
            answer(server,"research_candidates",symbols=["600001.SH"])
