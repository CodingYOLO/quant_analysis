"""V1 MOCK acceptance. Neither the live feed nor a provider is started."""
import time
from datetime import datetime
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
from mcp_server.factor_screen_preview import cached_session, load_existing_factor_cache


def client(*features):
    app = FastAPI()
    app.include_router(web.make_router(lambda: "MOCK", features=features))
    return TestClient(app)


@pytest.fixture
def sample(monkeypatch):
    snap = MarketSnapshot()
    now = time.time()
    rows = [dict(ts_code=f"60000{i}.SH", name="MOCK", price=10, prev_close=9,
                 ts=now - age, pct_chg=11.11, outer=40000, inner=10000, private="private")
            for i, age in enumerate((1, 3, 2, 400, -90, 1))]
    snap.update_many(rows)
    snap.update_external([{"ts_code": rows[-1]["ts_code"], "price": 11}])
    snap.update(dict(rows[0], ts_code="510300.SH"))
    monkeypatch.setattr(hub, "snapshot", lambda: snap)
    monkeypatch.setattr(hub, "_IND_MAP", {r["ts_code"]: "MOCK行业" for r in rows})
    monkeypatch.setattr(hub, "_CONCEPT_MAP", {"MOCK题材": set(hub._IND_MAP)})
    monkeypatch.setattr(web, "_status", lambda: {"freshness": "recent_unverified"})
    for name in ("_market_cache", "_research_cache"):
        monkeypatch.setattr(web, name, (0., {}))
    return snap, rows


def test_permissions_and_mixed_feed_coverage(sample):
    snap, rows = sample
    market = client("market")
    assert market.get("/api/mcp/research").status_code == 404
    assert market.get("/api/mcp/screen").status_code == 404
    assert market.get("/api/mcp/quotes").status_code == 404
    result = market.get("/api/mcp/market").json()
    assert not result["live"] and result["coverage"]["included"] == 3
    assert result["coverage"]["excluded_merged"] == 1
    assert result["coverage"]["excluded_invalid_or_stale"] == 2
    assert result["overview"]["breadth"]["up"] == 3
    sector = client("research").get("/api/mcp/research")
    assert sector.json()["research"]["industry_strength"][0]["n"] == 3
    assert "MOCK题材" not in sector.text and "600000" not in sector.text
    assert "leader" not in sector.text and "private" not in sector.text
    both = client("research", "concept").get("/api/mcp/research")
    assert both.json()["research"]["concept_strength"][0]["concept"] == "MOCK题材"
    assert len(both.content) < 65536
    assert snap.get(rows[-1]["ts_code"])["price"] == 11
    snap.update(rows[-1])
    assert not snap.read_l1()[1]


def test_batch_denies_unapproved_symbols_and_drops_stale_or_merged(sample):
    api = client("quotes")
    assert api.get("/api/mcp/quotes?codes=510300.SH").status_code == 422
    assert api.get("/api/mcp/quotes?codes=000001.SH").status_code == 422
    assert api.get("/api/mcp/quotes?codes=600001.SH&codes=600001.sh").status_code == 422
    response = api.get("/api/mcp/quotes", params={"codes": [r["ts_code"] for r in sample[1]]})
    assert [r["available"] for r in response.json()["rows"]] == [True]*3 + [False]*3
    assert "private" not in response.text and "outer" not in response.text
    assert client("quotes", "etf").get("/api/mcp/quotes?codes=510300.SH").json()["rows"][0]["available"]


def test_no_premature_today_or_stale_fallback(tmp_path):
    folder = tmp_path / "tushare_trade_cal"
    folder.mkdir()
    now = datetime(2026, 12, 21, 14, tzinfo=ZoneInfo("Asia/Shanghai"))
    assert cached_session(tmp_path, now) == (None, None)
    cal = folder / "20261218_20270101.parquet"
    pd.DataFrame({"cal_date": ["20261218", "20261219", "20261220", "20261221"],
                  "is_open": [1, 0, 0, 1]}).to_parquet(cal)
    assert cached_session(tmp_path, now) == (True, "20261218")
    assert cached_session(tmp_path, now.replace(hour=15)) == (True, "20261221")
    folder = tmp_path / "factor_table"
    folder.mkdir()
    for day in ("20261217", "20261221"):
        pd.DataFrame({"ts_code": ["600001.SH"]}).to_parquet(folder / f"{day}_v45.parquet")
    frame, reason = load_existing_factor_cache(tmp_path, as_of_date="20261221", required_day="20261218")
    assert frame is None and reason["required_day"] == "20261218"


def test_screen_route_exact_cache_no_provider(tmp_path, monkeypatch):
    folder = tmp_path / "factor_table"
    folder.mkdir()
    path = folder / "20200102_v45.parquet"
    pd.DataFrame([dict(ts_code="600001.SH", name="MOCK", industry="MOCK行业", rps120=82,
                       ret5=2., ma20=10, ma60=8, close=11)]).to_parquet(path)
    daily = tmp_path / "tushare_daily"
    daily.mkdir()
    pd.DataFrame([dict(ts_code="600001.SH", trade_date="20200102", close=11)]).to_parquet(
        daily / "20200102.parquet")
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(cache_dir=tmp_path))
    monkeypatch.setattr(web, "_session", lambda now: (True, "20200102"))
    monkeypatch.setattr(web, "_screen_cache", (None, 0., {}))
    api = client("screen")
    url = "/api/mcp/screen?keys=rps120_ge70"
    assert api.get(url + "&concept=x").status_code == 422
    assert api.get(url + "&mode=pullback").status_code == 422
    body = api.get(url).json()
    assert body["screen"]["rows"][0]["live_price"] is None
    assert body["screen"]["factor_date"] == "2020-01-02" and body["live"] is False
    assert api.get(url).status_code == 429
    assert list(folder.iterdir()) == [path]
    monkeypatch.setattr(web, "_session", lambda now: (None, None))
    assert client("screen").get(url).json()["available"] is False
