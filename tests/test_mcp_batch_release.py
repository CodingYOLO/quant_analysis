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
