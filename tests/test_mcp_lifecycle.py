"""Simulate cached sessions and feed restarts with no live connections."""
from datetime import datetime, timedelta
import os
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from app.data.fullpush.snapshot import MarketSnapshot
from app.strategy import realtime_hub as hub
from app.web import mcp_readonly as web
from mcp_server.freshness import observation, session_evidence

TZ = ZoneInfo("Asia/Shanghai")


def test_closing_switch_incomplete_replacement_and_restart(tmp_path, monkeypatch):
    for folder in ("tushare_trade_cal", "factor_table", "tushare_daily"):
        (tmp_path / folder).mkdir()
    pd.DataFrame({"cal_date": ["20261218", "20261219", "20261220", "20261221", "20261222"],
                  "is_open": [1, 0, 0, 1, 1]}).to_parquet(tmp_path / "tushare_trade_cal/20261218_20270101.parquet")

    class Clock(datetime):
        moment = datetime(2026, 12, 21, 14, tzinfo=TZ)

        @classmethod
        def now(cls, tz=None):
            return cls.moment.astimezone(tz)

    monkeypatch.setattr(web, "datetime", Clock)
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(cache_dir=tmp_path))
    monkeypatch.setattr(web, "_screen_cache", (None, 0., {}))
    monkeypatch.setattr(web, "_calendar_cache", (None, 0., (None, None)))
    def read():
        return web._screen(["rps120_ge70"], "", "", 8)

    def build(day, rps, close=10):
        row = dict(ts_code="600001.SH", name="MOCK", industry="MOCK", rps120=rps, ret5=1,
                   ma20=11, ma60=9, close=close)
        path = tmp_path / "factor_table" / f"{day}_v45.parquet"
        pd.DataFrame([row]).to_parquet(path)
        ts = datetime.strptime(day, "%Y%m%d").replace(hour=19, tzinfo=TZ).timestamp()
        os.utime(path, (ts, ts))

    def daily(day):
        pd.DataFrame([dict(ts_code="600001.SH", trade_date=day, close=10)]).to_parquet(
            tmp_path / "tushare_daily" / f"{day}.parquet")

    daily("20261218")
    build("20261218", 92)
    assert read()["screen"]["factor_date"] == "2026-12-18"
    Clock.moment = Clock.moment.replace(hour=15)
    assert read()["available"] is False
    daily("20261221")
    path = tmp_path / "factor_table/20261221_v45.parquet"
    path.write_bytes(b"MOCK-incomplete")
    app = FastAPI()
    app.include_router(web.make_router(lambda: "MOCK", features={"screen"}))
    res = TestClient(app).get("/api/mcp/screen?keys=rps120_ge70")
    assert res.status_code in (200, 503) and not res.json().get("available")
    Clock.moment = Clock.moment.replace(hour=20)
    build("20261221", 75, close=9)
    assert read()["available"] is False
    build("20261221", 75)
    assert read()["screen"]["rows"][0]["rps120"] == 75
    path.unlink()
    build("20261221", 85)
    os.utime(path, (Clock.moment.timestamp()-10,)*2)
    assert read()["screen"]["rows"][0]["rps120"] == 85
    Clock.moment = Clock.moment.replace(day=22, hour=9)
    web._calendar_cache = (None, 0., (None, None))
    web._screen_cache = (None, 0., {})
    assert read()["screen"]["factor_date"] == "2026-12-21"


def test_feed_loss_recovery_and_restart(monkeypatch):
    import time
    snap = MarketSnapshot()
    state = {"freshness": "live", "feed_running": True}
    monkeypatch.setattr(web, "_status", lambda: dict(state))
    monkeypatch.setattr(web, "_market_cache", (0., {}))
    monkeypatch.setattr(hub, "snapshot", lambda: snap)
    row = dict(ts_code="600001.SH", price=11, prev_close=10, pct_chg=10, ts=time.time())
    snap.update(row)
    assert web._market()["live"]
    state.update(freshness="stale_or_missing", feed_running=False)
    assert not web._market()["live"]
    snap = MarketSnapshot()
    web._market_cache = (0., {})
    assert not web._market()["available"]
    snap.update(row)
    state.update(freshness="live", feed_running=True)
    assert web._market()["live"]


@pytest.mark.parametrize("hour,minute,phase", [
    (8, 59, "pre_market"), (9, 15, "opening_auction"), (9, 25, "pre_open"),
    (9, 30, "continuous_am"), (11, 30, "lunch_break"), (13, 0, "continuous_pm"),
    (14, 57, "closing_auction"), (15, 0, "after_close")])
def test_market_boundary(hour, minute, phase):
    now = datetime(2026, 12, 21, hour, minute, tzinfo=TZ)
    assert session_evidence(now, True)["market_state"] == phase
    assert session_evidence(now, False)["closure"] == "holiday_or_exchange_closure"
    assert session_evidence(now - timedelta(days=1), False)["closure"] == "weekend"
    assert session_evidence(now, None)["market_state"] == "unknown"


def test_independent_release_clocks():
    now = datetime(2026, 12, 21, 13, tzinfo=TZ)
    for kind in ("chips", "daily_flow", "lhb", "indicators", "daily"):
        assert not observation(kind, now=now, actual_day="20261217", required_day="20261218")["usable"]
        assert not observation(kind, now=now, actual_day="20261218", required_day="20261218",
                               provisional=True)["usable"]
    stamp = now.timestamp() - 86400
    assert not observation("news", now=now, stamp=stamp, due=now)["usable"]
    assert observation("macro", now=now, stamp=stamp, due=now + timedelta(days=5))["usable"]
    assert not observation("macro", now=now, stamp=stamp)["usable"]
