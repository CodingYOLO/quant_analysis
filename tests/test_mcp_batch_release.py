"""Release 2. No service startup, secrets, real data or supplier connections."""
import json
import os
from datetime import datetime

import pandas as pd
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from app.web import mcp_readonly as web
from mcp_server import batch_policy as policy
from mcp_server.close_breadth import read_close, project_close

STAMP = datetime(2026, 12, 21, 17, tzinfo=web.SHANGHAI)


def create_archive(tmp_path):
    folder = tmp_path / "tail_archive"
    folder.mkdir()
    calendar = tmp_path / "tushare_trade_cal"
    calendar.mkdir()
    pd.DataFrame([dict(cal_date="20261221", is_open=1)]).to_parquet(
        calendar / "20261206_20270105.parquet")
    board = folder / "board_20261221.json"
    replay = dict(date="20261221", saved_at="15:00:30", board=dict(
        ok=True, as_of="15:00:12", count=1000, live=True, portfolio=["PRIVATE"],
        breadth=dict(total=1000, up=500, down=400, flat=100, extra="PRIVATE")))
    board.write_text(json.dumps(replay))
    tail = folder / "tail_20261221.parquet"
    df = pd.DataFrame(dict(trade_date=["20261221"]*1000,
                           ts_code=[f"60{i:04d}.SH" for i in range(1000)],
                           pct_chg=[1]*500+[-1]*400+[0]*100, close=[10]*1000, prev_close=[10]*1000))
    df.to_parquet(tail)
    for f in (board,tail):
        os.utime(f,(STAMP.timestamp()-30,)*2)
    return tmp_path, board, tail, df


@pytest.fixture
def archive(tmp_path):
    return create_archive(tmp_path)


def test_archive_projection_reuses_calendar_and_strips_private_columns(archive):
    root, board, tail, frame = archive
    obj = read_close(root, now=STAMP, mock=True)
    assert "PRIVATE" not in json.dumps(obj) and "ts_code" not in obj
    projected = project_close(obj, now=STAMP, mock=True)
    assert not projected["live"] and projected["up"] == 500
    assert projected["market_state"] == "after_close"
    assert projected["source"] == "MOCK archive" and projected["coverage_ratio"] is None
    for times in (STAMP.replace(hour=14), STAMP.replace(day=22)):
        with pytest.raises(ValueError):
            read_close(root, now=times, mock=True)
    tail.rename(tail.with_suffix(".stale"))
    with pytest.raises(OSError):
        read_close(root, now=STAMP, mock=True)


@pytest.mark.parametrize(("field","bad"),[
    ("pct_chg",-2),("ts_code","600001.SH"),("trade_date","20261218"),
    ("close",0),("prev_close",float("nan"))])
def test_partial_or_disagreeing_archive_is_unavailable(archive, field, bad):
    root, board, tail, frame = archive
    frame.loc[0,field] = bad
    frame.to_parquet(tail)
    os.utime(tail,(STAMP.timestamp()-30,)*2)
    with pytest.raises(ValueError):
        read_close(root, now=STAMP, mock=True)


def setup_flags(tmp_path,monkeypatch):
    tmp_path.chmod(0o700)
    path=tmp_path/"mcp-batch.json"
    def write(entries):
        candidate=path.with_suffix(".tmp")
        candidate.write_text(json.dumps(entries))
        candidate.chmod(0o600)
        os.replace(candidate,path)
    current=policy.current
    monkeypatch.setattr(policy,"current",lambda maximum: current(maximum,path))
    return path,write


@pytest.fixture
def flags(tmp_path,monkeypatch):
    return setup_flags(tmp_path,monkeypatch)


def client(ceiling):
    def auth(request: Request):
        if not request.headers.get("X-Test"):
            raise HTTPException(401)
        return "MOCK"
    app=FastAPI()
    app.include_router(web.make_router(auth,features={"market"},batch_max=ceiling))
    return TestClient(app)


def test_single_process_switches_and_immediate_revocation(flags,monkeypatch):
    path,write=flags
    paths=["/api/mcp/research","/api/mcp/quotes?codes=600000.SH","/api/mcp/screen?keys=ma20_up&view=count"]
    http=client(policy.SUPPORTED)
    assert all(http.get(p).status_code==401 for p in paths)
    http.headers.update({"X-Test":"MOCK"})
    assert all(http.get(p).status_code==404 for p in paths)
    monkeypatch.setattr(web,"_research",lambda s: {"scopes":sorted(s)})
    monkeypatch.setattr(web,"_quotes",lambda codes,etf:{"etf":etf})
    monkeypatch.setattr(web,"_screen_response",lambda *args: {"view":args[4]})
    monkeypatch.setattr(web,"_market_with_archive",lambda:{"archive":True})
    write(["archive","research","quotes","screen_count"])
    assert http.get("/api/mcp/market").json()=={"archive":True}
    assert http.get(paths[0]).json()=={"scopes":["archive","market","quotes","research","screen_count"]}
    assert http.get(paths[1].replace("600000","510300")).status_code==422
    assert http.get(paths[1]).json()=={"etf":False}
    assert http.get(paths[2].replace("count","detail")).status_code==403
    assert http.get(paths[2]+"&industry=x").status_code==403
    assert http.get(paths[2]).json()=={"view":"count"}
    write([])
    assert all(http.get(p).status_code==404 for p in paths)
    write(["research","screen"])
    assert http.get(paths[0]).status_code==404


def test_sector_request_can_only_narrow_site_scopes(flags, monkeypatch):
    _, write = flags
    http = client(policy.SUPPORTED)
    path = "/api/mcp/research?scope=research"
    write(["research", "concept", "flow"])
    assert http.get(path).status_code == 401
    http.headers.update({"X-Test": "MOCK"})
    monkeypatch.setattr(web, "_research", lambda s: {"scopes": sorted(s)})
    for query in ("scope=flow", "scope=market", "scope=research&scope=research", "debug=true"):
        assert http.get("/api/mcp/research?" + query).status_code == 422
    assert http.get(path).json() == {"scopes": ["research"]}
    write(["research"])
    for extra in ("concept", "flow"):
        assert http.get(path + "&scope=" + extra).status_code == 403


def test_malformed_or_overbroad_policy_is_off(flags):
    path,write=flags
    for value in (["flow"],["etf"],["screen_candidates"],["quotes"]*2,["market"],[True],{}):
        write(value)
        assert not policy.current(policy.SUPPORTED)
    write(["research","concept","flow","quotes","etf"])
    assert "flow" in policy.current(policy.SUPPORTED)
    assert not policy.current({"quotes"})
    path.chmod(0o644)
    assert not policy.current(policy.SUPPORTED)
    path.chmod(0o600)
    path.write_text("{")
    assert not policy.current(policy.SUPPORTED)
    path.rename(path.with_suffix(".bak"))
    path.symlink_to(path.with_suffix(".bak"))
    assert not policy.current(policy.SUPPORTED)


def test_revoke_during_request_discards_response(flags,monkeypatch):
    path,write=flags
    write(["concept","flow"])
    http=client({"concept","flow"})
    def reading(selected):
        assert selected=={"market","concept","flow"}
        write([])
        return {"leak": "PRIVATE"}
    monkeypatch.setattr(web,"_research",reading)
    response=http.get("/api/mcp/research",headers={"X-Test":"MOCK"})
    assert response.status_code==503 and "PRIVATE" not in response.text


def archive_client(root,write,monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return STAMP.astimezone(tz)
    monkeypatch.setattr(web,"datetime",Clock)
    monkeypatch.setattr(web,"_WEB_KIND","MOCK")
    monkeypatch.setattr(web,"_cache_dir",lambda:root)
    monkeypatch.setattr(web,"_calendar_cache",(None,0.0,(None,None)))
    write(["archive"])
    return client({"archive"})


def test_active_market_with_real_clock_mocked_uses_approved_archive(flags,archive,monkeypatch):
    response=archive_client(archive[0],flags[1],monkeypatch).get("/api/mcp/market",headers={"X-Test":"MOCK"})
    assert response.status_code==200 and response.json()["live"] is False
    assert response.json()["data_kind"]=="MOCK" and "PRIVATE" not in response.text


def test_reject_extra_parameters_before_access(flags):
    _, write = flags
    write(["quotes", "screen_count"])
    http = client(policy.SUPPORTED)
    http.headers.update({"X-Test": "MOCK"})
    assert http.get("/api/mcp/quotes?codes=600000.SH&raw=true").status_code == 422
    screen = "/api/mcp/screen?keys=ma20_up&view=count"
    assert http.get(screen + "&view=count").status_code == 422
    assert http.get(screen + "&fields=rows").status_code == 422


def test_batch_routes_feed_numeric_projections_with_synthetic_memory(flags, monkeypatch):
    """Use synthetic rows in the production schema. No real feed, credentials or IO."""
    from types import SimpleNamespace

    from app.data.fullpush.snapshot import MarketSnapshot
    from app.strategy import realtime_hub as hub
    from mcp_server import batch_output
    from mcp_server.p0_preview import source_status

    now = STAMP.replace(hour=10)
    epoch = now.timestamp()
    snap = MarketSnapshot()
    symbols = [f"60000{i}.SH" for i in range(5)]
    rows = [dict(ts_code=code, price=11., prev_close=10., vol=100, pct_chg=10.,
                 ts=epoch-1, inner=1., outer=100001., private="PRIVATE") for code in symbols]
    rows[3].pop("inner")
    rows[4]["vol"] = 0
    snap.update_many(rows)
    snap.update(dict(rows[0], ts_code="510300.SH"))
    monkeypatch.setattr(web, "time", SimpleNamespace(time=lambda: epoch, monotonic=lambda: epoch))
    monkeypatch.setattr(web, "_status", lambda: dict(data_kind="REAL", **source_status(
        now=now, trade_day=True, running=True, source="全推",
        snapshot_updated_at=epoch, fullpush_updated_at=epoch)))
    monkeypatch.setattr(web, "_research_cache", (0., {}))
    monkeypatch.setattr(hub, "snapshot", lambda: snap)
    monkeypatch.setattr(hub, "_IND_MAP", {c:"MOCK行业" for c in symbols})
    monkeypatch.setattr(hub, "_CONCEPT_MAP", {"MOCK题材":set(symbols)})
    _, write = flags
    write(["research", "concept", "flow", "quotes", "etf"])
    http = client(policy.SUPPORTED)
    http.headers.update({"X-Test": "MOCK"})
    scopes = {"research", "concept", "flow"}
    body = http.get("/api/mcp/research", params={"scope":sorted(scopes)}).json()
    result = batch_output.rankings(body, scopes, now)
    assert result["flow_coverage"] == {"valid":3, "sampled":4}
    assert result["rankings"]["concept_strength"][0]["n"] == 4
    assert result["rankings"]["industry_active_inflow"][0]["n"] == 3
    assert result["rankings"]["concept_active_flow"][0]["net_yi"] == 3.3
    assert "PRIVATE" not in str(result) and symbols[0] not in str(result)
    codes = [symbols[0], symbols[4], "510300.SH"]
    quotes = http.get("/api/mcp/quotes", params={"codes":codes}).json()
    prices = batch_output.quotes(quotes, codes, now)
    assert [r["available"] for r in prices["rows"]] == [True,False,True]
    assert "PRIVATE" not in str(prices) and "outer" not in str(prices)
