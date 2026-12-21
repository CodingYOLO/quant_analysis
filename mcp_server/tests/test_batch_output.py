"""Synthetic contract tests only. No Web access. REAL here is the input schema under test."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from mcp_server import batch_output as projection, real_server
from mcp_server.tests.test_breadth_only import sample, NOW

SECRET = "SHOULD_NEVER_BE_RETURNED"


def envelope():
    data = sample()
    data.update(data_kind="REAL", source="Web Mushuju L1 only")
    data["status"]["data_kind"] = "REAL"
    return data


def sector(flow=False):
    value = envelope()
    value.pop("overview")
    entry = dict(industry="MOCK行业", avg_pct=1.0, n=3, net_yi=3, private=SECRET)
    value.update(sector_scopes=sorted(["research","flow"] if flow else ["research"]),
                 research={"industry_strength":[dict(entry,up_ratio=1,coverage_ratio=.9)],
                           "industry_active_inflow":[entry], "industry_active_outflow":[],
                           "history":SECRET, "concept_strength":[entry]})
    return value


def batch():
    data = envelope()
    data.update(source="Web L1; merged fallback excluded", private=SECRET, rows=[
        dict(symbol="600001.SH", available=True, quote=dict(
            price=11,prev_close=10,pct_chg=10,ts=NOW.timestamp()-2,private=SECRET)),
        dict(symbol="600002.SH", available=True, quote=dict(
            price=12,prev_close=10,pct_chg=20,ts=NOW.timestamp()-301))])
    return data


def screening():
    return dict(data_kind="REAL", source="Web v45 closed daily cache", view="count",
                scope="screen", changes=False, live=False, private=SECRET, available=True, trade_day_confirmed=True,
                generated_at_shanghai="2026-12-18T20:10:00+08:00", required_day="20261218",
                query_time_shanghai=NOW.isoformat(),
                time_evidence=dict(category="screen", state="closed", usable=True,
                                   actual_day="20261218", required_day="20261218"),
                screen=dict(factor_version="v45",factor_date="2026-12-18",notice=SECRET,
                            coverage=dict(factor_rows=800,complete_rows=600,factor_matches=57)))


def test_scopes_exclude_unapproved_and_tiny_sectors():
    data = sector()
    out = projection.rankings(data, {"research"}, NOW)
    assert SECRET not in str(out) and "concept" not in str(out) and "net_yi" not in str(out)
    data = sector(True)
    scopes = {"flow","research"}
    assert projection.rankings(data, scopes, NOW)["rankings"]["industry_active_inflow"][0]["net_yi"] == 3
    data["research"]["industry_active_inflow"][0]["n"] = 1
    assert not projection.rankings(data, scopes, NOW)["rankings"]["industry_active_inflow"]
    with pytest.raises(ValueError):
        projection.rankings(data, {"research"}, NOW)
    with pytest.raises(ValueError):
        projection.rankings(data, scopes, NOW+timedelta(seconds=16))


def test_batch_row_times_symbols_and_etf():
    codes = ["600001.SH","600002.SH"]
    value = batch()
    result = projection.quotes(value, codes, NOW)
    assert result["included"] == 1 and SECRET not in str(result)
    assert result["rows"][1] == dict(symbol=codes[1],available=False)
    with pytest.raises(ValueError):
        projection.quotes(value, codes[::-1], NOW)
    for bad in (["510300.SH"], ["000001.SH"], codes*2, ["60005.SH"]):
        with pytest.raises(ValueError):
            projection.symbols_for(bad, {"quotes"})
    assert projection.symbols_for(["510300.sh"], {"quotes","etf"}) == ["510300.SH"]


def test_screen_only_allows_aggregate_and_current_partition():
    data = screening()
    out = projection.count(data,NOW)
    assert out["count"] == 57 and not out["live"] and SECRET not in str(out)
    for bad in ({"view":"detail"}, {"required_day":"20261221"}, {"changes":True},
                {"screen":dict(data["screen"],rows=[SECRET])}):
        with pytest.raises(ValueError):
            projection.count({**data, **bad},NOW)
    close = NOW.replace(hour=16)
    with pytest.raises(ValueError):
        projection.count(dict(data,query_time_shanghai=close.isoformat()),close)


def test_candidate_tool_calls_rebuild_responses(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return NOW.astimezone(tz)
    monkeypatch.setattr(real_server,"datetime",Clock)
    provider = SimpleNamespace(market=envelope,research=sector,quotes=lambda _:batch(),screen=lambda **kw:screening())
    service = real_server.build_real_server(provider, features={"market","research","quotes","screen_count"})
    async def exercise():
        for name,args in [("get_market_overview",{}),("get_sector_rankings",{}),
                          ("get_batch_quotes",{"codes":["600001.SH","600002.SH"]}),
                          ("screen_cached_stocks",{"keys":["ma20_up"]})]:
            result = await service.call_tool(name,args)
            assert SECRET not in str(result) and "DO_NOT_COPY" not in str(result)
    asyncio.run(exercise())
