"""MOCK fixtures sent through the production-shaped receiver contract, entirely offline."""
import asyncio
from datetime import timedelta

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import batch_output, real_server, v2_contract as out
from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_batch_output import NOW, SECRET, batch
from mcp_server.tests.test_dual_research import answer, grant
from mcp_server.tests.test_financial_tools import env
from mcp_server.tests.test_owner_session import local, tmp_path
from mcp_server.tests.test_v2_tools import body, SCAN
from mcp_server.tunnel import owner_session as auth, real_agent, real_service as svc


def scan():
    return body("scan", SCAN, dict(
        version="v45", keys=["above_ma20"], custom=[], preset="", industry="MOCK",
        order="rps120", factor_rows=4500, scope_rows=10, complete_rows=7, matched=3, funnel=[3],
        candidates=["600001.SH", "302000.SZ", "600002.SH"], listed_gem_verified=True, raw=SECRET))


def test_step_counts_ignore_missing_and_handle_ties_empty_and_no_change():
    custom = dict(col="pe_ttm", op="gt", val=0)
    summary = out._selection(100, 80, ["a","b"], [custom], [40,0,0])
    assert summary["missing"] == 20 and summary["rejected"] == 80
    assert summary["largest_drop_steps"] == [1,2]
    assert [s["retained_pct"] for s in summary["steps"]] == [50,0,None]
    assert summary["steps"][2]["condition"] == custom
    assert not out._selection(5, 5, ["a"], [], [5])["largest_drop_steps"]


@pytest.mark.parametrize("native", [False, True])
def test_one_authorized_batch_matches_exact_ranks_on_both_channels(env, local, monkeypatch, native):
    monkeypatch.setattr(real_agent, "check", lambda _:None)
    api = P0RealAccess() if native else env.api
    permit = (lambda s: grant(local.root,s)) if native else env.grant
    permit(SCAN | {"quotes"})
    calls = []
    def read(path):
        assert "with_quotes" not in path and path.startswith("/api/mcp/v2/scan?")
        calls.append("screen")
        payload = scan()
        payload["query_time"] = env.now.isoformat()
        return payload
    def quotes(codes):
        calls.append(codes)
        result = batch()
        result["rows"][1]["quote"]["ts"] = NOW.timestamp()-1
        return result
    api._read_web, api.quotes = read, quotes
    with auth.serve(local.session):
        server = real_server.build_real_server(api) if native else svc.build_service(resident=True)
        assert "每次新分析必须通过 MCP 重新读取最新有效数据" in server.instructions
        assert "不能用记忆、旧对话或上次行情代替查询" in server.instructions
        def ask(**opts):
            return answer(server,"screen_v45",keys=["above_ma20"],industry="MOCK",**opts)
        result = ask(with_quotes=True)
        assert SECRET not in str(result)
        q = result["candidate_quotes"]
        assert q["outside_quote_scope"] == ["302000.SZ"]
        assert q["factor_day"] == "2026-12-18" and q["trade_date"] == "2026-12-21"
        assert [r["screen_rank"] for r in q["rows"]] == [1,3]
        assert q["comparison"]["vs_median_pp"] == {"600001.SH":-5,"600002.SH":5}
        assert q["comparison"]["by_change"] == ["600002.SH","600001.SH"]
        assert len(local.prompts) == 1 and calls == ["screen", ["600001.SH","600002.SH"]]
        env.now += timedelta(seconds=6)
        assert "candidate_quotes" not in ask()
        permit(SCAN)
        schema = next(t.input_schema for t in asyncio.run(server.list_tools()) if t.name=="screen_v45")
        assert "with_quotes" not in schema["properties"]
        for bad in [True, 1, "true"]:
            with pytest.raises(ToolError):
                ask(with_quotes=bad)
        assert len(calls)==3


@pytest.mark.parametrize("mode", ["busy","holiday","revoked","after_read","lunch","none","invalid"])
def test_scope_recheck_no_replays_or_unverified_symbols(env,local,mode):
    env.grant(SCAN | {"quotes"})
    calls = []
    def read(path):
        calls.append("scan")
        value = scan()
        if mode == "revoked":
            env.grant(SCAN)
        if mode == "holiday":
            value["today_open"] = False
        if mode == "none":
            value["result"].update(candidates=[], funnel=[0], matched=0)
        if mode == "invalid":
            value["result"]["listed_gem_verified"] = False
        return value
    def quotes(codes):
        calls.append("quotes")
        if mode == "busy":
            raise RuntimeError(SECRET)
        if mode == "after_read":
            env.grant(SCAN)
        return batch()
    env.api._read_web, env.api.quotes = read, quotes
    if mode=="lunch":
        env.now = NOW.replace(hour=12)
    with auth.serve(local.session):
        server = svc.build_service(resident=True)
        def ask():
            return answer(server,"screen_v45",keys=["above_ma20"],industry="MOCK",with_quotes=True)
        if mode in {"busy","holiday","none"}:
            result = ask()
            assert not result["candidate_quotes"]["available"] and SECRET not in str(result)
            assert result["matched"] == (0 if mode == "none" else 3)
        else:
            with pytest.raises(ToolError):
                ask()
        assert calls == ([] if mode=="lunch" else ["scan","quotes"] if mode in {"busy","after_read"} else ["scan"])


def test_no_ranking_if_unrounded_skew_exceeds_ten_seconds():
    raw = batch()
    raw["rows"][1]["quote"]["ts"] = NOW.timestamp() - 12.001
    result = batch_output.quotes(raw, ["600001.SH","600002.SH"], NOW)
    assert result["included"] == 2 and not result["comparison"]["available"]
    assert "median_pct" not in result["comparison"]


def test_context_denominators_amount_rounding_and_no_unrequested_parts():
    themes = dict(available=True, note="", up=25, inflow=19, up_and_inflow=14, matched=60,
                  leaders=[dict(net_yi=3, net5_yi=1, prior_rank=5),
                           dict(net_yi=1, net5_yi=1.0001, prior_rank=8)])
    index = dict(close=105, ma20=100, pct1=-.01, pct20=4)
    parts = dict(themes=themes, indices=dict(available=True, series={"MOCK":index}))
    out._close_comparison(parts)
    assert themes["today_counts"] == dict(up_inflow=14, up_nonpositive=11, nonup_inflow=5,
                                         nonup_nonpositive=30)
    first, second = themes["leaders"]
    assert first["previous_four_net_yi"] == -2 and first["day_vs_prior_four"] == "opposite"
    assert first["rank_gain"] == 4 and second["day_vs_prior_four"] == "unclear"
    assert index["day_vs_20d"] == "opposite" and index["distance_ma20_pct"] == 5
    limited = {"themes":{"available":False}}
    out._close_comparison(limited)
    assert limited == {"themes":{"available":False}}


def test_control_for_missing_momentum_and_rounding():
    d = dict(direction="up", position="above_prior_high", prior20_high=103, closed_bars=45,
             volume_vs_prior20=.91, change_from_previous={
                 "macd_12_26_9":{"current_spread":-.01}, "kdj_9_3_3":{"current_spread":.0001}})
    e = out._period_evidence(d)
    assert e["retest_level"] == 103 and e["volume_vs_mean"] == "below"
    assert e["macd_vs_trend"]=="opposes" and e["kdj_vs_trend"]=="undetermined"
    unknown = out._period_evidence(dict(direction="unknown", position="unknown", closed_bars=9,
                                        volume_vs_prior20=None))
    assert unknown["volume_vs_mean"] == "unknown" and unknown["retest_level"] is None
    with pytest.raises(ValueError):
        out._period_evidence(dict(d, volume_vs_prior20=-1))


def test_flow_summary_does_not_depend_on_missing_chip_timestamp():
    code = "600001.SH"
    def window(start, amount, count):
        return dict(start=start, end="20261218", net_yi=amount, positive_days=count)
    flow = dict(available=True, prior_five_net_yi=-5, windows={
        "1":window("20261218",3,1), "5":window("20261214",-1,2), "20":window("20261123",1,9)})
    chip = dict(available=True,date="20261218",p15=9,median=10,p85=12,
                avg=10,winner=55,price_vs_avg_pct=1,position="inside")
    payload = dict(symbol=code, modified_at={"flows":"2026-12-18T16:00:00+08:00"},
                   parts={"chips":chip,"flows":flow})
    data = body("study",{"v2_chips","v2_flows"},payload)
    def read():
        return out.project(data,"study",dict(code=code,parts=["chips","flows"]),NOW)["parts"]
    r = read()
    assert not r["chips"]["available"]
    assert r["flows"]["previous_four_net_yi"] == -4
    assert r["flows"]["last_vs_previous_four"] == "opposite"
    assert r["flows"]["recent_minus_prior_five_yi"] == 4
    payload["modified_at"]["chips"] = payload["modified_at"]["flows"]
    flow["windows"]["5"]["positive_days"] = 0
    r = read()
    assert not r["flows"]["available"] and r["chips"]["central70_width_pct_median"] == 30


def test_rank_gain_can_hide_declining_participation():
    def session(date, latest):
        names = "BACDE" if latest else "ABCDE"
        return dict(day=date.replace("-",""),sample=date+"T15:00:10+08:00",leaders=[
            dict(industry=name,avg_pct=6-i,n=10,coverage_ratio=.9,
                 up_ratio=.4 if latest and name=="B" else .8) for i,name in enumerate(names)])
    r = body("rotation",{"v2_rotation","close_industry"},
             dict(sessions=[session("2026-12-17",False),session("2026-12-18",True)]))
    pairs = out.project(r,"rotation",{},NOW)
    assert pairs["positive_without_majority"] == pairs["rank_up_breadth_down"] == ["B"]
    assert pairs["retained"][0]["participation_change_pp"] == -40
