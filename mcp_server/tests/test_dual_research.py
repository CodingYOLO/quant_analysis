"""Synthetic Web inputs exercise both REAL entry points without any network or biometric calls."""
import asyncio
from datetime import timedelta
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server import batch_output, real_server
from mcp_server.tests.test_financial_tools import env, names, call, NOW, SECRET
from mcp_server.tests.test_batch_output import screening, envelope, sector
from mcp_server.tunnel import real_agent, real_service as svc, financial_tools as tools


SYMBOL = "600001.SH"
SNAPSHOT = "get_real_stock_snapshot"


def sample(now=NOW, **overrides):
    quote = dict(name="MOCK", price=11, prev_close=10, open=10.5, high=12, low=10,
                 pct_chg=10, vol=100, amount=10000, ts=now.timestamp()-1, private=SECRET)
    return dict(data_kind="REAL", source="existing Web in-memory realtime snapshot",
                symbol=SYMBOL, available=True, observed_at_utc=now.isoformat(),
                quote=dict(quote, **overrides), account=SECRET)


def grant(tmp_path, scopes, side="both"):
    for kind in ("permitted","enabled"):
        if side in (kind,"both"):
            path = tmp_path / f"codex-{kind}.json"
            path.write_text(json.dumps(sorted(scopes)))
            path.chmod(0o600)


def answer(server, tool, **kwargs):
    return asyncio.run(server.call_tool(tool, kwargs)).structured_content


def test_single_in_registered_codex_has_meaningful_results_without_spreading_to_chatgpt(env):
    reads=[]
    env.api.stock_quote=lambda code: reads.append(code) or sample()
    server=real_server.build_real_server(env.api)
    env.grant({"rules","latest_check"})
    chat=svc.build_service()
    assert names(server) == {SNAPSHOT,"get_data_capabilities"}
    assert SNAPSHOT not in names(chat)
    result=answer(server,SNAPSHOT,code=SYMBOL.lower())
    assert reads==[SYMBOL] and not env.approvals and not result["live"]
    assert SECRET not in str(result)
    stats=result["analysis"]
    assert stats["available"] and stats["provisional"]
    assert stats["gap_pct"]==5 and stats["since_open_pct"]==4.7619
    assert stats["amplitude_pct"]==20 and stats["range_position_pct"]==50
    assert stats["drawdown_from_high_pct"]==-8.3333
    for bad in ("510300.SH","000001.SH",SYMBOL+",600002.SH","invalid"):
        with pytest.raises(ToolError):
            call(server,SNAPSHOT,code=bad)
    with pytest.raises(ToolError):
        call(chat,SNAPSHOT,code=SYMBOL)
    assert reads==[SYMBOL]


@pytest.mark.parametrize("bad",[
    {"ts":NOW.timestamp()-301},{"ts":NOW.timestamp()+1},{"open":12.01},{"high":10.99},
    {"vol":0},{"price":float("nan")},{"prev_close":0},{"pct_chg":9.9},{"low":True},
    {"low":None},{"ts":None},{"price":{"unsafe":SECRET}},
])
def test_no_arithmetic_from_unsafe_data(bad):
    result=batch_output.snapshot(sample(**bad),SYMBOL,NOW)
    assert not result["analysis"]["available"] and SECRET not in str(result)
    assert "gap_pct" not in result["analysis"]


def test_single_price_day_no_division_by_zero_or_closed_inference():
    result=batch_output.snapshot(sample(open=11,high=11,low=11),SYMBOL,NOW)
    a=result["analysis"]
    assert a["amplitude_pct"]==0 and a["available"]
    assert not a["range_position_pct_defined"] and "range_position_pct" not in a
    for hour,minute in ((9,21),(11,31),(14,58),(15,3)):
        t=NOW.replace(hour=hour,minute=minute)
        assert not batch_output.snapshot(sample(t),SYMBOL,t)["analysis"]["available"]
    for changes in (dict(symbol="600002.SH"),dict(data_kind="MOCK"),dict(source="wrong"),
                    dict(observed_at_utc=(NOW-timedelta(seconds=31)).isoformat())):
        with pytest.raises(ValueError):
            batch_output.snapshot(dict(sample(),**changes),SYMBOL,NOW)


def test_chatgpt_single_has_independent_owner_gate_and_same_projection(env):
    env.api.stock_quote=lambda _:sample()
    desktop=real_server.build_real_server(env.api)
    env.grant({"single_quote"})
    chat=svc.build_service()
    env.decision=False
    with pytest.raises(ToolError):
        call(chat,SNAPSHOT,code=SYMBOL)
    assert not env.draws
    env.now+=timedelta(seconds=5)
    env.decision=True
    assert answer(desktop,SNAPSHOT,code=SYMBOL)==answer(chat,SNAPSHOT,code=SYMBOL)
    assert env.approvals==[{"purpose":"single"}]*2 and env.draws==1
    env.grant(set(),"permitted")
    with pytest.raises(ToolError):
        call(chat,SNAPSHOT,code=SYMBOL)
    assert env.draws==1


@pytest.fixture
def desktop(env,tmp_path,monkeypatch):
    # Private fixture with the same shape as a validated local helper release.
    base=tmp_path/"astock-real"
    release=base/"release-synthetic"
    release.mkdir(mode=0o700,parents=True)
    base.chmod(0o700)
    plist=tmp_path/"service.plist"
    plist.write_bytes(plistlib.dumps(real_agent.spec(release)))
    plist.chmod(0o600)
    monkeypatch.setattr(real_agent,"BASE",base)
    monkeypatch.setattr(real_agent,"PLIST",plist)
    return lambda: real_server.build_real_server(env.api)


def test_no_cross_channel_grant_and_consistent_capability_discovery(env,desktop,tmp_path):
    env.grant(tools.LIMIT)
    grant(tmp_path,tools.CODEX_LIMIT,"enabled")
    assert names(desktop())=={SNAPSHOT,"get_data_capabilities"}
    grant(tmp_path,{"market","screen_count","daily_indicators","close_concept"},"permitted")
    server=desktop()
    expected={SNAPSHOT,"get_data_capabilities","get_market_overview","screen_cached_stocks",
              "get_stock_technical","get_sector_rankings"}
    assert names(server)==expected
    assert {r["name"] for r in answer(server,"get_data_capabilities")["enabled_tools"]}==expected
    grant(tmp_path,tools.CODEX_LIMIT)
    assert "get_batch_quotes" not in names(server)
    assert "get_batch_quotes" in names(desktop())
    (tmp_path/"codex-enabled.json").chmod(0o644)
    assert names(desktop())=={SNAPSHOT,"get_data_capabilities"}
    assert names(server)==names(desktop())
    assert not answer(server,"get_data_capabilities")["v1_scopes"]
    with pytest.raises(ToolError):
        call(server,"get_market_overview")
    assert not env.draws and not env.approvals


@pytest.mark.parametrize(("scopes","tool","args","purpose"),[
    ({"market"},"get_market_overview",{},"breadth"),
    ({"research"},"get_sector_rankings",{},"sector"),
    ({"quotes"},"get_batch_quotes",{"codes":["600001.SH","600002.SH"]},"quotes"),
    ({"screen_count"},"screen_cached_stocks",{"keys":["ma20_up"]},"count"),
])
def test_matched_outputs_across_both_consumers(env,desktop,tmp_path,scopes,tool,args,purpose):
    grant(tmp_path,scopes)
    env.grant(scopes)
    chat=svc.build_service()
    codex=desktop()
    # Isolate rate-limit clock advances from the frozen snapshot projection.
    original=svc.time.time
    assert tool in names(chat) and tool in names(codex)
    first=answer(chat,tool,**args)
    svc.time.time=lambda: original()+5
    second=answer(codex,tool,**args)
    assert first==second and SECRET not in str(second)
    assert env.approvals==[{"purpose":purpose},{"purpose":purpose,"codex":True}]


def test_desktop_revokes_during_read_when_chatgpt_still_allowed(env,desktop,tmp_path):
    grant(tmp_path,{"market"})
    env.grant({"market"})
    server=desktop()
    env.api.market=lambda: grant(tmp_path,set(),"enabled") or envelope()
    with pytest.raises(ToolError):
        call(server,"get_market_overview")
    assert tools.permissions()=={"market"} and not tools.codex_permissions()
    assert env.approvals==[{"purpose":"breadth","codex":True}]


def listed(server, name):
    return next(t for t in asyncio.run(server.list_tools()) if t.name == name)


def test_only_granted_arguments_in_fresh_lists(env, desktop, tmp_path):
    env.grant({"latest_check", "rules"})
    overview = listed(svc.build_service(), "get_market_overview")
    assert "只核验" in overview.description and not overview.input_schema["properties"]
    grant(tmp_path, {"research", "screen_count", "screen_candidates", "daily_indicators"})
    server = desktop()
    def params(tool):
        return set(listed(server, tool).input_schema["properties"])
    assert params("get_stock_technical") == {"code","indicators"}
    assert not params("get_sector_rankings")
    assert params("screen_cached_stocks") == {"keys", "candidates"}
    grant(tmp_path, {"screen_count"})
    assert params("screen_cached_stocks") == {"keys"}
    assert "get_stock_technical" not in names(server)
    assert not env.draws and not env.approvals


def test_both_channels_candidate_screening_separates_intraday_from_closed(env,desktop,tmp_path):
    scopes = {"screen_count","screen_candidates","screen_changes"}
    grant(tmp_path, scopes)
    env.grant(scopes)
    def screen(**options):
        assert options["changes"] is True and options["limit"] == 5
        data = screening()
        rows = [dict(ts_code=f"60000{i}.SH", matched=[tools.RULES["ma20_up"]],
                     observation=dict(state="crossed_below", near_reference=False, price=SECRET,
                                      provisional=True, quote_at_shanghai=(NOW-timedelta(seconds=age)).isoformat()))
                for i,age in enumerate((0, 15, 310, 400, -1))]
        data.update(changes=True,view="candidates")
        data["screen"].update(rows=rows,record_count=5)
        return data
    env.api.screen = screen
    def result(server):
        return answer(server,"screen_cached_stocks",keys=["ma20_up"],candidates=True,changes=True)
    first = result(desktop())
    svc.time.time = lambda: env.now.timestamp()+5
    assert result(svc.build_service()) == first
    assert SECRET not in str(first) and first["observed"] == 2 and len(first["rows"]) == 5
    assert first["rows"][0]["observation"]["provisional"]
    assert first["rows"][-1]["observation"] == {"state":"unknown"}


def test_bars_only_no_indicators_or_silent_substitution(env, desktop, tmp_path):
    tool = "get_stock_technical"
    reads = []
    def read(code, scopes):
        reads.append(scopes)
        return dict(data_kind="REAL",source="Web Tushare closed daily cache",code=code,scopes=sorted(scopes),
                    frequency="D",adjustment="none",live=False,trade_date="2026-12-18",required_day="20261218",
                    query_time=NOW.isoformat(),today_open=True,sessions=65,indicators=SECRET,
                    generated_at="2026-12-18T16:00:00+08:00",
                    bars=[dict(period_end=f"202612{day:02d}",open=2,high=3,low=1,close=2,other=SECRET)
                          for day in (7,8,9,10,11,14,15,16,17,18)])
    env.api.technical = read
    grant(tmp_path, {"daily_indicators","daily_bars"})
    old = desktop()
    grant(tmp_path, {"daily_bars"})
    with pytest.raises(ToolError):
        answer(old,tool,code=SYMBOL)
    assert not reads
    server = desktop()
    assert set(listed(server,tool).input_schema["properties"]) == {"bars","code"}
    first = answer(server,tool,code=SYMBOL)
    env.grant({"daily_indicators","daily_bars"})
    svc.time.time = lambda: env.now.timestamp()+5
    assert answer(svc.build_service(),tool,code=SYMBOL,bars=True) == first
    assert reads == [{"daily_bars"}]*2 and len(first["bars"]) == 10
    assert "indicators" not in first and SECRET not in str(first)


@pytest.mark.parametrize("price,opening,change,divergence", [
    (11, 11.5, 10, "positive_but_below_open"),
    (9, 8.5, -10, "negative_but_above_open"),
])
def test_intraday_price_direction_can_differ_from_daily_change(price, opening, change, divergence):
    data = sample(price=price, open=opening, pct_chg=change, low=8)
    analysis = batch_output.snapshot(data, SYMBOL, NOW)["analysis"]
    assert analysis[divergence] and analysis["since_open_pct"] * change < 0
    assert not analysis["at_day_high"] and not analysis["at_day_low"]


def test_do_not_explain_duplicate_or_conflicting_sector_lists():
    for name in ("industry_strength","industry_active_outflow","industry_active_inflow"):
        data = sector(flow=True)
        src = data["research"]["industry_active_inflow"][0]
        rows = data["research"][name]
        rows.append(dict(src, net_yi=-1) if name.endswith("outflow") else
                    dict(rows[0], industry="MOCK第二组", net_yi=5) if name.endswith("inflow") else rows[0])
        with pytest.raises(ValueError):
            batch_output.rankings(data, {"flow", "research"}, NOW)


@pytest.mark.parametrize("client", ["codex","chatgpt"])
def test_market_to_industry_to_screen_keeps_separate_dates_and_missing_coverage(client,env,desktop,tmp_path):
    scopes = {"market","research","flow","screen_count","quotes"}
    grant(tmp_path, scopes)
    env.grant(scopes)
    env.api.research = lambda scopes: sector(flow=True)
    server = desktop() if client == "codex" else svc.build_service()
    assert all(name in server.instructions for name in
               ("get_market_overview","get_sector_rankings","screen_cached_stocks","get_batch_quotes"))
    assert "get_stock_technical" not in server.instructions
    assert "当前对话模型" in server.instructions and "判断失效" in server.instructions
    assert "分化" in listed(server, "get_sector_rankings").description
    assert "样本缺口" in listed(server, "get_market_overview").description
    calls = iter(range(0,20,5))
    svc.time.time = lambda: env.now.timestamp() + next(calls)
    breadth = answer(server,"get_market_overview")
    groups = answer(server,"get_sector_rankings")
    count = answer(server,"screen_cached_stocks",keys=["ma20_up","rps120_ge70"])
    quotes = answer(server,"get_batch_quotes",codes=[SYMBOL,"600002.SH"])
    assert breadth["partial"] and breadth["net_advances"] == 0 and breadth["up_percent"] == 33.33
    assert groups["trade_date"] == breadth["trade_date"] == quotes["trade_date"] == "2026-12-21"
    assert groups["rankings"]["industry_active_inflow"][0]["net_yi"] == 3
    assert count["factor_date"] == "20261218" and count["combination"] == "AND" and len(count["rules"]) == 2
    assert count["count"] == 57 and "rows" not in count
    assert quotes["included"] == 1 and not quotes["rows"][1]["available"]
    assert len(env.approvals) == 4 and SECRET not in str([breadth,groups,count,quotes])


def test_isolated_chatgpt_release_has_all_required_imports():
    # LaunchAgent deploys only a fixed list of modules, never the whole project.
    source = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder)/"mcp_server"
        (target/"tunnel").mkdir(parents=True)
        for rel in (*real_agent.MODULES, *("tunnel/"+name for name in real_agent.TUNNEL)):
            shutil.copyfile(source/rel, target/rel)
        check = """
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from mcp_server.tunnel import financial_tools as tools
assert Path(tools.__file__).resolve().is_relative_to(Path.cwd())
tools.permissions = lambda: tools.LIMIT
srv = tools.build(None)
names = {t.name for t in asyncio.run(srv.list_tools())}
assert names == {'get_real_stock_snapshot','get_market_overview','get_sector_rankings',
                 'get_batch_quotes','screen_cached_stocks','get_stock_technical','describe_screen_rules'}
assert 'mcp_server.catalog' not in sys.modules
"""
        subprocess.run([sys.executable,"-I","-B","-c",check], cwd=folder, timeout=15, check=True,
                       env={"HOME": folder,"PATH":"/usr/bin:/bin"})


def close_inputs(env):
    env.now = NOW.replace(hour=17)
    day = env.now.date().isoformat()
    stamp = env.now.replace(hour=15,minute=0,second=2,microsecond=0)
    common = dict(source="Web closed session v1",data_kind="REAL",live=False,
                  trade_date=day,required_day=day.replace("-",""),as_of=stamp.isoformat(),
                  query_time=env.now.isoformat(),today_open=True)
    summary = dict(common,scopes=["last_breadth"],archive=dict(
        schema="web_close_replay_v1",data_kind="REAL",session="after_close",trade_date=day,
        as_of="15:00:02",saved_at="15:00:09",live=False,total=1000,up=200,down=790,flat=10))
    groups = [dict(industry="MOCK甲",n=5,up_ratio=.4,avg_pct=2,coverage_ratio=.9,other=SECRET),
              dict(industry="MOCK乙",n=4,up_ratio=.75,avg_pct=1,coverage_ratio=1)]
    sectors = dict(common,scopes=["close_flow","close_industry"],rankings={"industry_strength":groups},
                   rotation=dict(base_at=stamp.replace(hour=14,minute=30).isoformat(),groups=1,pairs=4,
                       increases=[dict(industry="MOCK甲",n=4,start_yi=-3,end_yi=-1,delta_yi=2)],
                       decreases=[]))
    env.api.last_close = lambda: summary
    env.api.research = lambda scopes: sectors
    return sectors


CONTEXT = {"last_breadth","close_industry","close_flow","overview_context"}


@pytest.mark.parametrize("client", ["codex","chatgpt"])
def test_one_prompt_for_verified_close_with_industry_and_signed_tail_changes(client,env,desktop,tmp_path):
    close_inputs(env)
    env.grant(CONTEXT)
    grant(tmp_path,CONTEXT)
    server = desktop() if client=="codex" else svc.build_service()
    result = answer(server,"get_market_overview")
    assert env.approvals[0]["purpose"]=="overview_close" and len(env.approvals)==1
    context = result["industry_context"]
    assert context["ranked_groups_shown"]==2 and context["majority_advancing_groups"]==1
    a,b = context["leaders"]
    assert not a["majority_up"] and a["up"]==2 and a["vs_market_percentage_points"]==20
    assert a["tail_change_yi"]==2 and a["tail_end_yi"]==-1 and a["tail_n"]==4
    assert "tail_change_yi" not in b and b["majority_up"] and SECRET not in str(result)


@pytest.mark.parametrize("failure",["denied","revoke","time","ratio","timeout","disabled","unavailable"])
def test_context_never_leaks_on_invalid_secondary_or_changed_consent(failure,env):
    data = close_inputs(env)
    env.grant(CONTEXT if failure!="disabled" else CONTEXT-{"overview_context"})
    server=svc.build_service()
    seen=[]
    def fetch(scopes):
        seen.append(scopes)
        if failure=="revoke":
            env.grant(CONTEXT-{"close_flow"})
        if failure=="timeout":
            raise TimeoutError(SECRET)
        return data
    env.api.research=fetch
    if failure=="denied":
        env.decision=False
    if failure=="time":
        data["as_of"] = data["as_of"].replace("15:00:02","15:00:09")
    if failure=="ratio":
        data["rankings"]["industry_strength"][0]["up_ratio"]=.345
    if failure=="unavailable":
        data["data_kind"]="MOCK"
    if failure in {"denied","revoke"}:
        with pytest.raises(ToolError):
            answer(server,"get_market_overview")
        assert len(seen)==int(failure=="revoke")
        return
    result=answer(server,"get_market_overview")
    assert result["up"]==200 and SECRET not in str(result) and "MOCK甲" not in str(result)
    if failure=="disabled":
        assert not seen and "industry_context" not in result
    else:
        assert result["industry_context"]["available"] is False and len(seen)==1


def test_live_joint_request_rechecks_lag_and_does_not_include_overnight_flows(env):
    env.grant({"market","research","overview_context","close_industry","close_flow"})
    server=svc.build_service()
    result=answer(server,"get_market_overview")
    assert result["industry_context"]["tail_estimates"] is None
    assert result["industry_context"]["leaders"][0]["up"]==3
    assert env.approvals==[{"purpose":"overview_industry"}]
    env.now += timedelta(seconds=5)
    env.api.research=lambda scopes:dict(sector(),sample_at_epoch=NOW.timestamp()-12)
    assert not answer(server,"get_market_overview")["industry_context"]["available"]
