"""The candidate Web routes are exercised with synthetic data only."""

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
import time

from app.data.fullpush.snapshot import MarketSnapshot
from app.strategy import trade_calendar
from app.web import mcp_readonly


def test_snapshot_metadata_is_atomic_and_calendar_does_not_fetch(monkeypatch):
    snap = MarketSnapshot()
    snap.update({"ts_code": "600001.SH", "price": 10})
    state = snap.read_status()
    assert state["source"] == "全推" and state["count"] == 1
    assert state["fullpush_at"] == state["updated_at"]
    monkeypatch.setattr(trade_calendar, "_CACHE", {"key": "", "open": set()})
    assert trade_calendar.cached_trading_day("20261221") is None


def test_candidate_routes_enforce_auth_and_bounds(monkeypatch):
    def auth():
        raise HTTPException(status_code=401, detail="MOCK unauthorized")

    app = FastAPI()
    app.include_router(mcp_readonly.make_router(auth, features={"market", "quotes", "screen", "research"}))
    client = TestClient(app)
    assert client.get("/api/mcp/status").status_code == 401
    assert client.get("/api/mcp/quotes", params=[("codes", str(n)) for n in range(9)]).status_code == 401

    no_password_app = FastAPI()
    no_password_app.include_router(mcp_readonly.make_router(lambda: "anonymous"))
    assert TestClient(no_password_app).get("/api/mcp/status").status_code == 503

    def allowed():
        return "MOCK user"

    app2 = FastAPI()
    app2.include_router(mcp_readonly.make_router(allowed, features={"market", "quotes", "screen", "research"}))
    client2 = TestClient(app2)
    monkeypatch.setattr(mcp_readonly, "_status", lambda: {"data_kind": "MOCK", "freshness": "unknown"})
    monkeypatch.setattr(mcp_readonly, "_market", lambda: {"data_kind": "MOCK"})
    monkeypatch.setattr(mcp_readonly, "_quotes", lambda codes, etf: {"data_kind": "MOCK", "codes": codes})
    assert client2.get("/api/mcp/status").json()["data_kind"] == "MOCK"
    assert client2.get("/api/mcp/market").json()["data_kind"] == "MOCK"
    assert client2.get("/api/mcp/quotes", params=[("codes", "600001.SH")]).json()["codes"] == ["600001.SH"]
    assert client2.get("/api/mcp/quotes", params=[("codes", str(n)) for n in range(9)]).status_code == 422
    assert client2.get("/api/mcp/history?kind=industry&minutes=61").status_code == 404
    monkeypatch.setattr(mcp_readonly, "_research", lambda concept: {"data_kind": "MOCK", "scope": "research"})
    assert client2.get("/api/mcp/research").json()["scope"] == "research"
    monkeypatch.setattr(mcp_readonly, "_screen", lambda *args: {"data_kind": "MOCK", "scope": "screen"})
    assert client2.get("/api/mcp/screen?mode=pullback").status_code == 422
    assert client2.get("/api/mcp/screen?keys=rps120_ge70").json()["scope"] == "screen"
    assert client2.get("/api/mcp/screen?mode=invalid").status_code == 422


def test_default_router_keeps_unapproved_data_routes_closed(monkeypatch):
    app = FastAPI()
    app.include_router(mcp_readonly.make_router(lambda: "MOCK user"))
    monkeypatch.setattr(mcp_readonly, "_status", lambda: {"data_kind": "MOCK"})
    client = TestClient(app)
    assert client.get("/api/mcp/status").status_code == 200
    for path in ("/api/mcp/market", "/api/mcp/history?kind=breadth",
                 "/api/mcp/quotes?codes=600001.SH", "/api/mcp/research", "/api/mcp/screen"):
        assert client.get(path).status_code == 404


def test_market_uses_only_memory_and_reuses_five_second_cache(monkeypatch):
    from app.strategy import realtime_hub as hub

    calls = []
    rows = [{"ts_code": f"60000{i}.SH", "price": 10.0, "pct_chg": 1.0, "prev_close": 9.9,
             "ts": time.time(), "name": "MOCK",
             "inner": 100000, "outer": 200000} for i in range(3)]

    class Snapshot:
        def read_l1(self):
            calls.append("copy")
            return {r["ts_code"]: r for r in rows}, set()

    monkeypatch.setattr(hub, "snapshot", lambda: Snapshot())
    monkeypatch.setattr(hub, "_IND_MAP", {row["ts_code"]: "MOCK行业" for row in rows})
    monkeypatch.setattr(hub, "_CONCEPT_MAP", {"MOCK概念": {row["ts_code"] for row in rows}})
    monkeypatch.setattr(mcp_readonly, "_status", lambda: {"data_kind": "MOCK"})
    monkeypatch.setattr(mcp_readonly, "_market_cache", (0.0, {}))
    first = mcp_readonly._market()
    second = mcp_readonly._market()
    assert calls == ["copy"]
    assert first == second
    assert first["overview"]["breadth"]["up"] == 3
    assert "industry_active_flow" not in first and "active_flow_estimate" not in first["overview"]
    monkeypatch.setattr(mcp_readonly, "_research_cache", (0.0, {}))
    research = mcp_readonly._research({"research", "concept", "flow"})["research"]
    assert research["industry_active_inflow"][0]["industry"] == "MOCK行业"
    assert research["concept_active_flow"][0]["concept"] == "MOCK概念"


def test_main_router_requires_real_basic_credentials_without_startup(monkeypatch):
    from types import SimpleNamespace
    from app.web import main

    monkeypatch.setattr(main, "get_settings", lambda: SimpleNamespace(
        web_username="MOCK-user", web_password="MOCK-password"))
    monkeypatch.setattr(mcp_readonly, "_status", lambda: {"data_kind": "MOCK"})
    client = TestClient(main.app)  # no lifespan entry, so local background tasks do not start
    assert client.get("/api/mcp/status").status_code == 401
    response = client.get("/api/mcp/status", auth=("MOCK-user", "MOCK-password"))
    assert response.status_code == 200
    assert response.json()["data_kind"] == "MOCK"
    assert client.get("/api/mcp/market", auth=("MOCK-user", "MOCK-password")).status_code == 404
    assert client.get("/api/mcp/quotes?codes=600001.SH",
                      auth=("MOCK-user", "MOCK-password")).status_code == 404
    assert client.get("/api/mcp/research", auth=("MOCK-user", "MOCK-password")).status_code == 404
    assert client.get("/api/mcp/screen?mode=pullback",
                      auth=("MOCK-user", "MOCK-password")).status_code == 404


def test_market_concurrent_misses_make_one_snapshot_copy(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.strategy import realtime_hub as hub

    copies = []
    class Snapshot:
        def read_l1(self):
            copies.append(1)
            return {"600001.SH": {"price": 10, "pct_chg": 1}}, set()

    monkeypatch.setattr(hub, "snapshot", lambda: Snapshot())
    monkeypatch.setattr(hub, "_IND_MAP", {})
    monkeypatch.setattr(hub, "_CONCEPT_MAP", {})
    monkeypatch.setattr(mcp_readonly, "_status", lambda: {"data_kind": "MOCK"})
    monkeypatch.setattr(mcp_readonly, "_market_cache", (0.0, {}))
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: mcp_readonly._market(), range(8)))
    assert copies == [1]
    assert all(result == results[0] for result in results)


def test_market_failure_does_not_poison_cache(monkeypatch):
    from app.strategy import realtime_hub as hub

    attempts = []
    class Snapshot:
        def read_l1(self):
            attempts.append(1)
            if len(attempts) == 1:
                raise RuntimeError("MOCK snapshot copy failed")
            return {}, set()

    monkeypatch.setattr(hub, "snapshot", lambda: Snapshot())
    monkeypatch.setattr(hub, "_IND_MAP", {})
    monkeypatch.setattr(hub, "_CONCEPT_MAP", {})
    monkeypatch.setattr(mcp_readonly, "_status", lambda: {"data_kind": "MOCK"})
    monkeypatch.setattr(mcp_readonly, "_market_cache", (0.0, {}))
    with pytest.raises(RuntimeError, match="MOCK snapshot"):
        mcp_readonly._market()
    assert mcp_readonly._market()["overview"]["stock_count"] == 0
    assert len(attempts) == 2


def test_research_concurrent_requests_share_one_snapshot_copy(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from collections import deque
    import time
    from app.strategy import realtime_hub as hub

    calls = []
    now = time.time()
    rows = [{"ts_code": f"60000{i}.SH", "name": f"MOCK股票{i}", "ts": now - 2,
             "prev_close": 10, "price": 10, "pct_chg": i, "inner": 100000, "outer": 200000,
             "vol_ratio": 1.5} for i in range(1, 4)]

    def read_l1():
        calls.append(1)
        return {r["ts_code"]: r for r in rows}, set()

    monkeypatch.setattr(hub.snapshot(), "read_l1", read_l1)
    monkeypatch.setattr(hub, "_IND_MAP", {r["ts_code"]: "MOCK行业" for r in rows})
    monkeypatch.setattr(hub, "_CONCEPT_MAP", {})
    monkeypatch.setattr(hub, "_SECTOR_HISTORY", deque())
    monkeypatch.setattr(mcp_readonly, "_status", lambda: {"data_kind": "MOCK"})
    monkeypatch.setattr(mcp_readonly, "_research_cache", (0.0, {}))
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: mcp_readonly._research(), range(8)))
    assert len(calls) == 1
    assert all(result == results[0] for result in results)
    assert results[0]["research"]["coverage"]["recent_quote_rows"] == 3
