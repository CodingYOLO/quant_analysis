"""MOCK market scope, no Web lifespan, socket or production settings."""
from datetime import datetime
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.data.fullpush.snapshot import MarketSnapshot
from app.strategy import realtime_hub as hub
from app.web import mcp_readonly as web
from mcp_server.p0_preview import SHANGHAI, source_status


@pytest.fixture
def clock(monkeypatch):
    now = datetime(2026, 12, 21, 10, tzinfo=SHANGHAI)
    state = SimpleNamespace(now=now, opened=True, running=True, snap=MarketSnapshot())

    def status():
        return dict(data_kind="MOCK", private="secret", **source_status(
            now=state.now, trade_day=state.opened, running=state.running,
            source="全推", snapshot_updated_at=state.now.timestamp(),
            fullpush_updated_at=state.now.timestamp()))
    monkeypatch.setattr(web, "time", SimpleNamespace(time=lambda: state.now.timestamp(),
                                                     monotonic=lambda: state.now.timestamp()))
    monkeypatch.setattr(web, "_status", status)
    monkeypatch.setattr(web, "_market_cache", (0., {}))
    monkeypatch.setattr(hub, "snapshot", lambda: state.snap)
    return state


def row(state, i, **changes):
    return dict(dict(ts_code=f"60{i:04d}.SH", ts=state.now.timestamp()-2, price=11, prev_close=10,
                     pct_chg=10, vol=2, name="private", inner=15, outer=2), **changes)


def test_only_breadth_and_coverage(clock):
    overrides = [{}, {"price": 9, "pct_chg": -10}, {"price": 10, "pct_chg": 0},
                 {"vol": 0}, {"suspended": True}, {"price": float("nan")}, {"pct_chg": None},
                 {"ts": clock.now.timestamp()-301}, {"ts": clock.now.timestamp()+1},
                 {"prev_close": 0}, {"vol": -1}, {"ts_code": "510300.SH"}, {}]
    clock.snap.update_many([row(clock, i, **changes) for i, changes in enumerate(overrides)])
    clock.snap.update_external([{"ts_code": "600012.SH", "price": 12}])
    app = FastAPI()
    app.include_router(web.make_router(lambda: "MOCK", features={"market"}))
    client = TestClient(app)
    path = "/api/mcp/market"
    assert client.get(path+"?codes=bad").status_code == 422
    assert client.get("/api/mcp/research").status_code == 404
    response = client.get(path)
    assert response.status_code == 200
    assert client.get(path).status_code == 429
    value = response.json()
    assert value["trade_date"] == "2026-12-21" and value["quality"] == "partial"
    assert value["data_kind"] == "MOCK" and value["live"]
    cov = value["coverage"]
    assert cov["included"] == 3 and cov["snapshot_a_shares"] == 12
    assert cov["coverage_ratio"] == .25 and cov["excluded_merged"] == 1
    assert cov["excluded_halted_or_no_trade"] == 2 and cov["excluded_stale"] == 1
    assert value["overview"] == {"stock_count": 3, "breadth": {
        "up": 1, "down": 1, "flat": 1, "up_ratio": .333333}}
    for forbidden in ("600012.SH", "private", "secret", "turnover", "inner", "limit_up", "price", "net_yi"):
        assert forbidden not in response.text


def test_empty_and_midnight(clock):
    empty = web._market()
    assert empty["coverage"]["coverage_ratio"] is None
    assert empty["overview"]["breadth"]["up_ratio"] is None and not empty["available"]
    clock.now = clock.now.replace(hour=23, minute=59, second=59)
    clock.snap.update(row(clock, 1))
    assert web._market()["available"]
    clock.now = clock.now.replace(day=22, hour=0, minute=0, second=1)
    assert not web._market()["available"]


@pytest.mark.parametrize("hour,opened,phase", [(12, True, "lunch_break"), (16, True, "after_close"),
                                              (10, False, "non_trading_day"), (10, None, "unknown")])
def test_no_false_live(clock, hour, opened, phase):
    clock.opened = opened
    clock.now = clock.now.replace(hour=hour)
    clock.snap.update(row(clock, 1))
    body = web._market()
    assert body["status"]["market_state"] == phase and not body["live"]
    if opened is not True:
        assert body["trade_date"] is None
    if opened is False:
        assert not body["available"]


def test_cache_refreshes_on_disconnect(clock):
    clock.snap.update(row(clock, 1))
    assert web._market()["live"]
    clock.running = False
    assert not web._market()["live"]
    clock.running = True
    assert web._market()["live"]


def test_sector_scopes_and_flow_samples_never_share_output(clock, monkeypatch):
    rows = [row(clock, i, pct_chg=p, outer=100, inner=1000100)
            for i, p in enumerate((3, 2, -1, 4))]
    rows[-1].pop("outer")
    clock.snap.update_many(rows)
    codes = {r["ts_code"] for r in rows}
    monkeypatch.setattr(hub, "_IND_MAP", {c: "MOCK-ind" for c in codes})
    monkeypatch.setattr(hub, "_CONCEPT_MAP", {"MOCK-theme": codes})
    monkeypatch.setattr(web, "_research_cache", (0., {}))

    def read(*scopes):
        app = FastAPI()
        app.include_router(web.make_router(lambda: "MOCK", features=scopes))
        response = TestClient(app).get("/api/mcp/research")
        assert response.status_code == 200
        assert "60000" not in response.text and "private" not in response.text
        return response.json()["research"]

    result = read("research", "flow")
    top = result["industry_strength"][0]
    assert top["n"] == 4 and top["avg_pct"] == 2 and top["up_ratio"] == .75
    assert top["flow_n"] == 3 and top["net_yi"] == -33
    assert top["price_flow"] == "divergent" and "unknown" in result["history"]
    assert "net_yi" not in str(read("research"))
    only_theme = read("concept")
    assert only_theme["concept_strength"][0]["n"] == 4
    assert "industry_strength" not in only_theme and "net_yi" not in str(only_theme)
    with pytest.raises(ValueError):
        read("flow")
    monkeypatch.setattr(hub, "_CONCEPT_MAP", {})
    clock.now = clock.now.replace(minute=2)
    assert read("concept")["concept_strength"] == []


def test_verified_history_only(clock):
    from mcp_server.research_preview import scoped_rankings
    rows = [row(clock, i) for i in range(3)]
    mapping = {r["ts_code"]: "MOCK" for r in rows}
    now = clock.now.timestamp()
    history = [(now-60+i*20, {"MOCK": i}) for i in range(4)]
    result = scoped_rankings(rows, mapping, None, now_epoch=now, flow=True, history=history)
    assert result["industry_flow_history"][0]["complete_samples"]
    history[1] = (now-40, {})
    result = scoped_rankings(rows, mapping, None, now_epoch=now, flow=True, history=history)
    assert "unknown" in result["history"]


def test_delayed_rows_cannot_borrow_live_feed_status(clock):
    clock.snap.update(row(clock, 1, ts=clock.now.timestamp()-35))
    assert web._market()["timeliness"] == "recent_unverified"
    assert not web._market()["live"]


def test_market_cold_calendar_no_provider_or_writes(clock, monkeypatch):
    from functools import lru_cache
    from app import config
    from app.data.composite_provider import CompositeProvider
    from app.strategy import trade_calendar
    from pathlib import Path
    import sqlite3
    import threading

    def forbidden(*args, **kwargs):
        pytest.fail("unexpected external work")

    monkeypatch.setattr(config, "get_settings", lru_cache(maxsize=1)(forbidden))
    monkeypatch.setattr(CompositeProvider, "__init__", forbidden)
    monkeypatch.setattr(Path, "mkdir", forbidden)
    monkeypatch.setattr(sqlite3, "connect", forbidden)
    monkeypatch.setattr(threading.Thread, "start", forbidden)
    monkeypatch.setattr(hub.FullPushClient, "__init__", forbidden)
    monkeypatch.setattr(trade_calendar, "cached_trading_day", lambda date: None)
    monkeypatch.setattr(web, "_calendar_cache", (None, 0., (None, None)))
    assert web._session(clock.now) == (None, None)
    clock.snap.update(row(clock, 1))
    assert web._market()["available"]
