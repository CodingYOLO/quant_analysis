"""Offline site boundary tests. Synthetic partitions only. REAL tests input validation."""
import json
import os

import pandas as pd
import pytest

from tests.test_mcp_batch_release import STAMP, create_archive, client, setup_flags, web, policy
from tests.test_mcp_screen_views import scenario
from mcp_server import batch_output as output
from mcp_server.closed_research import read_research
from mcp_server.research_preview import scoped_rankings


NEXT = STAMP.replace(day=22, hour=9)


@pytest.fixture
def partition(tmp_path):
    root, board, tail, df = create_archive(tmp_path)
    pd.DataFrame(dict(cal_date=["20261221","20261222"], is_open=[1,1])).to_parquet(
        root / "tushare_trade_cal/20261207_20270106.parquet")
    base = tail.parent / "base_20261221.json"
    at = "14:30:00"
    base.write_text(json.dumps(dict(at=at, data={c:[10,1,100] for c in df.ts_code})))
    df["industry"] = ["MOCK甲"]*500 + ["MOCK乙"]*500
    df["base_at"] = at
    df["net_day_yi"] = [2]*500 + [-1]*500
    df["tail_net_yi"] = df.net_day_yi - 1
    df.to_parquet(tail)
    os.utime(base, (STAMP.replace(hour=14, minute=30).timestamp(),)*2)
    os.utime(tail, (STAMP.timestamp()-30,)*2)
    return root, base, tail, df


def test_closed_breadth_crosses_midnight_but_not_the_next_close(partition):
    root, base, tail, df = partition
    scopes = {"last_breadth"}
    body = read_research(root, scopes, now=NEXT)
    summary = output.closed(body, scopes, NEXT)
    assert summary["historical"] and not summary["live"] and summary["trade_date"] == "2026-12-21"
    assert summary["checked_at"] == NEXT.isoformat() and summary["net_advances"] == 100
    assert summary["up_percent"] == 50 and "PRIVATE" not in str(body) and "ts_code" not in str(body)
    for bad in (dict(data_kind="MOCK"),dict(today_open=None),dict(scopes=["close_industry"]),
                dict(query_time=NEXT.replace(hour=8).isoformat()),dict(as_of=NEXT.isoformat()),
                dict(archive=dict(body["archive"],up=501))):
        with pytest.raises(ValueError):
            output.closed(dict(body, **bad), scopes, NEXT)
    with pytest.raises((ValueError,OSError)):
        read_research(root, scopes, now=NEXT.replace(hour=17))


def test_rotation_and_missing_concepts_are_independent(partition):
    root, base, tail, df = partition
    scopes = policy.CLOSE_SECTORS
    body = read_research(root, scopes, now=NEXT)
    out = output.closed(body, scopes, NEXT)
    assert "archive" not in body and "ts_code" not in str(body)
    assert out["missing"] == ["close_concept"] and out["available"]
    assert out["rankings"]["industry_strength"][0]["avg_pct"] == 1
    assert out["rotation"]["increases"][0]["delta_yi"] == 500
    assert out["rotation"]["decreases"][0]["delta_yi"] == -1000
    body["rotation"]["increases"][0]["delta_yi"] = 1
    with pytest.raises(ValueError):
        output.closed(body, scopes, NEXT)
    base.rename(base.with_suffix(".missing"))
    out = output.closed(read_research(root,scopes,now=NEXT),scopes,NEXT)
    assert out["available"] and set(out["missing"]) == {"close_concept","close_flow"}
    df.loc[1,"ts_code"] = df.loc[0,"ts_code"]
    df.to_parquet(tail)
    os.utime(tail, (STAMP.timestamp()-30,)*2)
    with pytest.raises(ValueError):
        read_research(root, scopes, now=NEXT)


def test_ignore_late_concept_mapping_and_deduplicate(partition):
    root, base, tail, df = partition
    scopes = {"close_concept"}
    folder = root/"ths_concept_members"
    folder.mkdir()
    path = folder / STAMP.strftime("%GW%V.parquet")
    pd.DataFrame(dict(concept_name=["MOCK"]*4, member_code=df.ts_code.iloc[[0,0,1,500]])).to_parquet(path)
    os.utime(path,(STAMP.timestamp(),)*2)
    assert not output.closed(read_research(root,scopes,now=NEXT),scopes,NEXT)["available"]
    os.utime(path,(STAMP.replace(hour=10).timestamp(),)*2)
    body = read_research(root, scopes, now=NEXT)
    assert "rotation" not in body
    out = output.closed(body,scopes,NEXT)
    assert out["rankings"]["concept_strength"][0]["n"] == 3
    assert out["rankings"]["concept_strength"][0]["avg_pct"] == .33


def test_ignore_zero_or_missing_order_flow_without_losing_price_sample():
    epoch = NEXT.replace(hour=10).timestamp()
    rows = [dict(ts_code=c,pct_chg=p,ts=epoch,price=10,prev_close=10,inner=0,outer=100)
            for c,p in zip("ABC",[1,1,-1])]
    out = scoped_rankings(rows, None, {"MOCK":["A","A","B","C"]},now_epoch=epoch,flow=True)
    assert out["coverage"]["valid_flow_rows"] == 0
    assert out["concept_strength"][0]["n"] == 3 and out["concept_strength"][0]["avg_pct"] == .33
    with pytest.raises(ValueError):
        scoped_rankings(rows+rows,{},None,now_epoch=epoch)


def test_authenticated_selection_does_not_inherit_permissions(monkeypatch, tmp_path):
    _, write = setup_flags(tmp_path,monkeypatch)
    http = client(policy.EXTENDED)
    monkeypatch.setattr(web,"_closed_read",lambda scopes: {"scopes": sorted(scopes)})
    path = "/api/mcp/market?view=last_close"
    ranks = "/api/mcp/research?scope=close_industry"
    assert http.get(path).status_code == 401
    http.headers.update({"X-Test":"MOCK"})
    write(["archive","research"])
    assert http.get(path).status_code == http.get(ranks).status_code == 403
    write(["last_breadth","close_industry"])
    assert http.get(path).json()["scopes"] == ["last_breadth"]
    assert http.get(ranks).json()["scopes"] == ["close_industry"]
    assert http.get(ranks+"&scope=concept").status_code == 422
    assert http.get(ranks+"&scope=close_flow").status_code == 403
    write(["close_flow"])
    assert http.get(ranks).status_code == 403


def test_candidate_changes_require_specific_scope(scenario, tmp_path, monkeypatch):
    _,write = setup_flags(tmp_path,monkeypatch)
    http = client(policy.EXTENDED)
    http.headers.update({"X-Test":"MOCK"})
    path="/api/mcp/screen?keys=rps120_ge70&view=candidates&changes=true&limit="
    write(["screen_count","screen_candidates"])
    assert http.get(path+"5").status_code == 403
    write(["screen_count","screen_candidates","screen_changes"])
    assert http.get(path+"6").status_code == 422
    assert http.get(path.replace("candidates","detail")+"5").status_code == 403
    body = http.get(path+"5").json()
    assert body["data_kind"] == "MOCK"
    out = output.candidates(dict(body,data_kind="REAL"), ["rps120_ge70"], STAMP.replace(hour=10), True)
    assert out["observed"] == 1 and out["count"] == 3
    assert out["rows"][0]["observation"]["state"] == "crossed_below"
    assert out["rows"][1]["observation"]["state"] == out["rows"][2]["observation"]["state"] == "unknown"
    assert "price" not in str(out) and "MOCK-industry" not in str(out)


@pytest.fixture
def daily_files(tmp_path):
    from datetime import timedelta

    day = STAMP.date()
    cal = tmp_path / "tushare_trade_cal"
    daily = tmp_path / "tushare_daily"
    daily.mkdir()
    cal.mkdir()
    dates = pd.date_range(day-timedelta(days=530),day)
    df = pd.DataFrame(dict(cal_date=dates.strftime("%Y%m%d"), is_open=(dates.weekday < 5).astype(int)))
    df.to_parquet(cal / f"{df.cal_date.iloc[0]}_20261221.parquet")
    df.tail(16).to_parquet(cal / "20261206_20270105.parquet")
    paths = []
    for i, date in enumerate(df[df.is_open==1].tail(65).cal_date):
        path = daily/f"{date}.parquet"
        pd.DataFrame([dict(ts_code="600001.SH",trade_date=date,open=i+2,close=i+3,high=i+4,low=i+1,
                           vol=1,name="PRIVATE")]).to_parquet(path)
        os.utime(path,(STAMP.timestamp()-30,)*2)
        paths.append(path)
    return tmp_path, paths


def test_daily_study_uses_fixed_closed_cache_no_future_or_missing_days(daily_files):
    from mcp_server.daily_research import read_daily

    cache, paths = daily_files
    def read(scopes):
        return read_daily(cache,"600001.SH",scopes,now=STAMP)
    indicators = {"daily_indicators"}
    data = read(indicators)
    assert "bars" not in data
    out = output.daily(data,"600001.SH",indicators,STAMP)
    assert out["indicators"]["ma"]["ma60"] == 37.5 and "PRIVATE" not in str(out)
    assert "bars" not in out and "vol" not in out
    data = read({"daily_bars"})
    assert "indicators" not in data and "vol" not in str(data)
    out = output.daily(data,"600001.SH",{"daily_bars"},STAMP)
    assert out["bars"][-1]["close"] == 67 and len(out["bars"]) == 10
    data["bars"][0]["period_end"] = data["bars"][1]["period_end"]
    with pytest.raises(ValueError):
        output.daily(data,"600001.SH",{"daily_bars"},STAMP)
    with pytest.raises(ValueError):
        read_daily(cache,"510300.SH",indicators,now=STAMP)
    paths[5].rename(paths[5].with_suffix(".missing"))
    with pytest.raises(OSError):
        read(indicators)


def test_daily_route_is_opt_in_and_limited(tmp_path,monkeypatch):
    _,write=setup_flags(tmp_path,monkeypatch)
    http=client(policy.EXTENDED)
    url="/api/mcp/technical?code=600001.SH&scope=daily_indicators"
    assert http.get(url).status_code == 401
    http.headers.update({"X-Test":"MOCK"})
    assert http.get(url).status_code == 403
    write(["daily_indicators"])
    monkeypatch.setattr(web,"_daily_read",lambda code,scopes: dict(code=code,scopes=sorted(scopes)))
    assert http.get(url+"&scope=daily_bars").status_code == 403
    assert http.get(url+"&code=600001.SH").status_code == 422
    assert http.get(url.replace("600001.SH","510300.SH")).status_code == 422
    assert http.get(url+"&date=20261214").status_code == 422
    assert http.get(url).json() == dict(code="600001.SH",scopes=["daily_indicators"])
    assert http.get(url).status_code == 429


def test_laggards_reverse_sort_without_changing_the_sample(partition):
    root, *_ = partition
    scopes = {"close_industry","weakest"}
    body = read_research(root,scopes,now=NEXT)
    out = output.closed(body,scopes,NEXT)
    assert out["ordering"] == "weakest" and "rotation" not in out
    rows = out["rankings"]["industry_strength"]
    assert rows[0]["industry"] == "MOCK乙" and rows[0]["n"] == 500
    body["rankings"]["industry_strength"].reverse()
    with pytest.raises(ValueError):
        output.closed(body,scopes,NEXT)


def test_reviewed_payload_is_complete_and_keeps_current_policy(tmp_path,monkeypatch):
    from hashlib import sha256
    from scripts import prepare_mcp_research as plan
    monkeypatch.setattr(plan.prior.tempfile,"tempdir",str(tmp_path))
    stage=plan.stage()
    manifest=json.loads((stage/"manifest.json").read_text())
    assert manifest["requires_separate_approval"] and manifest["initial_additions"] == []
    assert manifest["baseline"] == plan.BASE and len(plan.BASE) == 11
    assert len(manifest["require_absent"]) == len(manifest["replace"]) == 3
    assert set(manifest["maximum"]) == policy.EXTENDED
    assert len(manifest["payload"]) == 6
    for name, digest in manifest["payload"].items():
        assert sha256((stage/"payload"/name).read_bytes()).hexdigest() == digest == plan.TARGET[name]
    ns={}
    path=stage/"payload"/plan.prior.ROUTER
    exec(compile(path.read_bytes(),str(path),"exec"),ns)
    assert ns["BATCH_MAX"] == policy.EXTENDED
    _,write=setup_flags(tmp_path,monkeypatch)
    write(["archive","screen_count"])
    assert policy.current(ns["BATCH_MAX"]) == {"archive","screen_count"}
    http=client(ns["BATCH_MAX"])
    http.headers.update({"X-Test":"MOCK"})
    assert http.get("/api/mcp/market?view=last_close").status_code == 403
    assert http.get("/api/mcp/technical?code=600001.SH&scope=daily_bars").status_code == 403
