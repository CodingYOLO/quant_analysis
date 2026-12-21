"""Offline contracts only. Synthetic records marked REAL exercise strict input validation."""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server.real_access import P0RealAccess
from mcp_server.tests.test_batch_output import NOW, SECRET, batch, envelope, screening, sector
from mcp_server.tunnel import financial_tools as tools, real_service as svc


@pytest.fixture
def env(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    monkeypatch.setattr(svc.c, "STATE", tmp_path)
    for name in ("PAUSED", "STOP"):
        monkeypatch.setattr(svc, name, tmp_path/name)
    monkeypatch.setattr(svc, "policy", lambda: {})
    state = SimpleNamespace(now=NOW, draws=0, approvals=[], decision=True)
    state.api = SimpleNamespace(market=envelope, quotes=lambda codes: batch(),
                                 screen=lambda **kw: screening(), research=lambda scopes: sector())

    def grant(scopes, which="both"):
        for key in ("permitted", "enabled"):
            if which in (key, "both"):
                path = tmp_path/("real-" + key + ".json")
                path.write_text(json.dumps(sorted(scopes)))
                path.chmod(0o600)
    state.grant = grant

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return state.now.astimezone(tz)

    @contextmanager
    def read():
        state.draws += 1
        yield state.api

    def allow(*args, **kwargs):
        state.approvals.append(kwargs)
        return state.decision

    monkeypatch.setattr(tools, "website", read)
    monkeypatch.setattr(tools, "datetime", Clock)
    monkeypatch.setattr(svc, "datetime", Clock)
    monkeypatch.setattr(svc, "time", SimpleNamespace(time=lambda: state.now.timestamp()))
    monkeypatch.setattr(svc.owner, "confirm", allow)
    monkeypatch.setattr(svc.archive, "collect", lambda: [
        state.now.date().isoformat(), "15:00:02", "15:00:10", state.now.isoformat()])
    return state


def call(server, name, **args):
    return str(asyncio.run(server.call_tool(name, args)))


def names(server):
    tools_list = asyncio.run(server.list_tools())
    assert all(t.input_schema["additionalProperties"] is False for t in tools_list)
    return {t.name for t in tools_list}


def test_latest_receipt_and_own_rules_without_market_scopes(env, monkeypatch):
    env.now = NOW.replace(day=22, hour=1)
    env.grant({"rules", "latest_check"})
    server = svc.build_service()
    assert names(server) == {"get_market_overview", "describe_screen_rules"}
    reads = []

    def collect(*, latest):
        reads.append(latest)
        return ["2026-12-21", "15:00:31", "15:00:32", env.now.isoformat()]

    monkeypatch.setattr(tools.archive_check, "collect", collect)
    result = call(server, "get_market_overview")
    assert "2026-12-21" in result and "historical" in result and "up_ratio" not in result
    env.now += timedelta(seconds=5)
    rules = call(server, "describe_screen_rules")
    assert all(key in rules for key in tools.FACTORS) and "AND" in rules and "matches" not in rules
    assert reads == [True] and not env.draws
    assert env.approvals == [{"purpose":"latest_check"}, {"purpose":"rules"}]
    env.now += timedelta(seconds=5)
    env.grant(set(), "enabled")
    for name in names(server):
        with pytest.raises(ToolError):
            call(server, name)
    assert len(env.approvals) == 2 and reads == [True]


def test_new_scopes_cannot_read_on_denial_or_accept_parameters(env):
    env.grant({"rules", "latest_check"})
    server = svc.build_service()
    env.decision = False
    for name in names(server):
        with pytest.raises(ToolError, match="参数"):
            call(server, name, day="20261221")
        with pytest.raises(ToolError, match="本人"):
            call(server, name)
        env.now += timedelta(seconds=5)
    assert not env.draws and len(env.approvals) == 2


def test_discovery_needs_both_files_and_cannot_escalate(env, tmp_path):
    legacy = {"get_market_overview"}
    env.grant(tools.LIMIT, "enabled")
    assert names(svc.build_service()) == legacy
    env.grant({"screen_count", "etf", "flow"}, "permitted")
    assert tools.permissions() == {"screen_count"}
    server = svc.build_service()
    assert names(server) == legacy | {"screen_cached_stocks"}
    env.grant(tools.LIMIT)
    for tool, args in (("get_batch_quotes", {"codes":["600001.SH"]}),
                       ("screen_cached_stocks", {"keys":["ma20_up"], "limit":1}),
                       ("screen_cached_stocks", {"keys":["unknown"]}),
                       ("screen_cached_stocks", {"keys":["ma20_up"]*2}),
                       ("get_market_overview", {})):
        with pytest.raises(ToolError):
            call(server, tool, **args)
    (tmp_path/"real-permitted.json").chmod(0o644)
    assert not tools.permissions() and not env.approvals and not env.draws


def test_shared_gate_and_minimal_projections(env):
    env.grant({"market", "research", "screen_count", "quotes"})
    server = svc.build_service()
    received = []
    env.api.research = lambda scopes: received.append(scopes) or sector()
    env.api.screen = lambda **kw: received.append(kw) or screening()
    for tool, args, label in (
        ("get_market_overview", {}, "up_ratio"),
        ("get_sector_rankings", {}, "industry_strength"),
        ("get_batch_quotes", {"codes":["600001.SH","600002.SH"]}, "600002.SH"),
        ("screen_cached_stocks", {"keys":["ma20_up"]}, "factor_date"),
    ):
        result = call(server, tool, **args)
        assert label in result and SECRET not in result and "DO_NOT_COPY" not in result
        if tool == "get_market_overview":
            with pytest.raises(ToolError, match="限流"):
                call(server, "get_sector_rankings")
        env.now += timedelta(seconds=5)
    assert env.approvals == [{"purpose":p} for p in ("breadth","sector","quotes","count")]
    assert received == [{"research"},dict(mode="factor",keys=["ma20_up"],view="count",limit=1,changes=False)]
    assert env.draws == 4


def test_revocation_before_and_after_site_read(env, monkeypatch):
    env.grant({"quotes","etf","market"})
    server = svc.build_service()
    monkeypatch.setattr(svc.owner, "confirm", lambda *a, **kw: env.grant({"quotes","market"}) or True)
    with pytest.raises(ToolError):
        call(server, "get_batch_quotes", codes=["510300.SH"])
    assert env.draws == 0
    env.now += timedelta(seconds=5)
    env.api.market = lambda: env.grant({"quotes"}) or envelope()
    with pytest.raises(ToolError):
        call(server, "get_market_overview")
    assert env.draws == 1


def test_archive_is_independent_from_live_and_legacy_receipt(env):
    env.grant({"archive"})
    server = svc.build_service()
    with pytest.raises(ToolError):
        call(server, "get_market_overview")
    env.now = NOW.replace(hour=16)
    env.api.market = lambda: dict(schema="web_close_replay_v1", data_kind="REAL", session="after_close",
        trade_date=env.now.date().isoformat(), as_of="15:00:03", saved_at="15:00:15",
        live=False, total=1000, up=400, down=400, flat=200)
    result = call(server, "get_market_overview")
    assert "up_ratio" in result and "official_close" in result
    env.grant({"market"})
    env.now += timedelta(seconds=5)
    receipt = call(server, "get_market_overview")
    assert "archive_verified" in receipt and "up_ratio" not in receipt
    assert env.draws == 1 and env.approvals == [{"purpose":"breadth"},{"archive_check":True}]


def test_no_read_on_denial_no_mock_or_too_old_on_success(env):
    env.grant({"research"})
    server = svc.build_service()
    env.decision = False
    with pytest.raises(ToolError, match="本人"):
        call(server, "get_sector_rankings")
    assert not env.draws
    env.decision = True
    for delta, kind in [(5,"MOCK"), (16,"REAL")]:
        env.now = NOW + timedelta(seconds=delta)
        env.api.research = lambda _: dict(sector(), data_kind=kind)
        with pytest.raises(ToolError, match="数据源"):
            call(server, "get_sector_rankings")
    assert env.draws == 2


def test_web_selection_has_fixed_target_and_no_unreviewed_parameters(monkeypatch):
    access = P0RealAccess()
    monkeypatch.setattr(access, "_read_web", lambda path: path)
    assert access.research({"concept","flow"}) == "/api/mcp/research?scope=concept&scope=flow"
    for scopes in ({"flow"}, {"research","all"}, set()):
        with pytest.raises(ValueError):
            access.research(scopes)


def test_approved_access_is_one_short_lived_handle_with_no_copied_secret(tmp_path, monkeypatch):
    from mcp_server import ssh_tunnel

    tmp_path.chmod(0o700)
    project = tmp_path/"astock-agent"
    project.mkdir()
    source = project/".env"
    source.write_text("# synthetic only")
    release = tmp_path/"release"
    release.mkdir(mode=0o700)
    ref = release/"project-root"
    ref.write_text(str(project))
    ref.chmod(0o600)
    monkeypatch.setattr(tools.c, "HOME", tmp_path)
    monkeypatch.setattr(tools.c, "ROOT", release)
    calls = []

    class NoNetwork:
        _port = 12345

        def _ensure(self):
            calls.append("opened")

        def close(self):
            calls.append("closed")

    monkeypatch.setattr(ssh_tunnel, "ManagedRealAccess", NoNetwork)
    with pytest.raises(RuntimeError):
        with tools.website() as api:
            assert api._env_file == source and api._port == 12345
            raise RuntimeError("unavailable")
    assert calls == ["opened", "closed"] and list(release.iterdir()) == [ref]
    source.rename(project/"other")
    source.symlink_to(project/"other")
    with pytest.raises(PermissionError):
        with tools.website():
            pytest.fail("redirected secret path")
    assert calls == ["opened","closed"]


def test_screen_results_are_opt_in_and_restricted_to_codes(env):
    keys = ["ma20_up"]
    name = "screen_cached_stocks"
    env.grant({"screen_count"})
    count_only = svc.build_service()
    env.grant({"screen_count","screen_candidates"})
    for args in (dict(candidates=True),dict(candidates="true"),dict(changes=True)):
        with pytest.raises(ToolError):
            call(count_only,name,keys=keys,**args)
    server = svc.build_service()
    with pytest.raises(ToolError):
        call(server,name,keys=keys,candidates=True,changes=True)
    assert not env.draws and not env.approvals
    data = screening()
    data.update(view="candidates")
    rows = [dict(ts_code=f"60000{i}.SH", matched=[tools.RULES[keys[0]]],
                 price=SECRET, observation=SECRET) for i in range(5)]
    data["screen"].update(rows=rows,record_count=len(rows))
    env.api.screen = lambda **kw: data
    out = call(server,name,keys=keys,candidates=True)
    assert "600000.SH" in out and SECRET not in out and "observation" not in out
    assert env.approvals == [{"purpose":"candidates"}]
    rows[0]["ts_code"] = rows[1]["ts_code"]
    with pytest.raises(ValueError):
        tools.batch_output.candidates(data,keys,env.now)


def test_previous_close_is_explicit_and_never_fallback_on_live_failure(env):
    env.now = NOW.replace(day=22,hour=8)
    stats = dict(schema="web_close_replay_v1",data_kind="REAL",session="after_close",
                 trade_date="2026-12-21",as_of="15:00:31",saved_at="15:00:32",live=False,
                 total=1000,up=600,down=350,flat=50)
    body = dict(source="Web closed session v1", scopes=["last_breadth"], data_kind="REAL", live=False,
                trade_date="2026-12-21", required_day="20261221", as_of="2026-12-21T15:00:31+08:00",
                query_time=env.now.isoformat(),today_open=True,archive=stats)
    env.grant({"market","last_breadth","close_industry"})
    server = svc.build_service()
    env.api.last_close = lambda: body
    out = call(server,"get_market_overview")
    assert "historical" in out and "up_percent" in out and "net_advances" in out
    env.now += timedelta(seconds=5)
    env.api.research = lambda scopes: dict(body,scopes=sorted(scopes),rankings=dict(
        industry_strength=[dict(industry="MOCK",n=5,avg_pct=1,up_ratio=.6,coverage_ratio=.5,extra=SECRET)]))
    out = call(server,"get_sector_rankings")
    assert "MOCK" in out and "archive" not in out and SECRET not in out and "net_advances" not in out
    env.now = env.now.replace(hour=10)
    def outage():
        raise TimeoutError
    env.api.market = outage
    with pytest.raises(ToolError):
        call(server,"get_market_overview")
    assert env.draws == 3


def test_quote_inconsistent_price_is_not_live():
    value = batch()
    value["rows"][0]["quote"]["pct_chg"] = -10
    out = tools.batch_output.quotes(value,["600001.SH","600002.SH"],NOW)
    assert not out["available"] and "price" not in str(out["rows"])


def test_indicator_grant_never_includes_bars_or_etfs(env):
    env.grant({"daily_indicators"})
    server=svc.build_service()
    name="get_stock_technical"
    assert name in names(server)
    for args in (dict(code="510300.SH"),dict(code="600001.SH",bars=True),dict(code="600001.SH",bars=1),
                 dict(code="600001.SH",indicators=False),dict(code="600001.SH",frequency="D")):
        with pytest.raises(ToolError):
            call(server,name,**args)
    assert not env.draws and not env.approvals
    def technical(symbol,scopes):
        assert scopes=={"daily_indicators"}
        return dict(data_kind="REAL",source="Web Tushare closed daily cache",code=symbol,scopes=sorted(scopes),
                    frequency="D",adjustment="none",live=False,trade_date="2026-12-18",required_day="20261218",
                    query_time=env.now.isoformat(),today_open=True,sessions=65,bars=[SECRET],
                    generated_at="2026-12-18T16:00:00+08:00",indicators=dict(
                        ma=dict(ma5=2,ma10=2,ma20=2,ma60=3,extra=SECRET),
                        macd_12_26_9=dict(dif=1,dea=1,hist=0),
                        boll_20_2=dict(mid=2,upper=3,lower=1),
                        kdj_9_3_3=dict(k=1,d=1,j=1)))
    env.api.technical = technical
    result=call(server,name,code="600001.SH")
    assert "ma60" in result and "bars" not in result and SECRET not in result
    assert env.approvals == [{"purpose":"daily_indicators"}]


def test_explicit_last_close_and_weak_ranks_never_escalate(env):
    env.grant({"market","research","flow"})
    server=svc.build_service()
    with pytest.raises(ToolError):
        call(server, "get_market_overview", last_close=True)
    with pytest.raises(ToolError):
        call(server, "get_sector_rankings", weakest=True)
    assert not env.draws and not env.approvals
    env.grant({"research","flow","weakest"})
    def fetch(scopes):
        assert scopes == {"research","weakest"}
        return dict(sector(),sector_scopes=sorted(scopes))
    env.api.research = fetch
    out=call(svc.build_service(),"get_sector_rankings",weakest=True)
    assert "weakest" in out and "net_yi" not in out
