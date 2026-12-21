"""The candidate Web routes are exercised with synthetic data only."""

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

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
    app.include_router(mcp_readonly.make_router(auth))
    client = TestClient(app)
    assert client.get("/api/mcp/status").status_code == 401
    assert client.get("/api/mcp/quotes", params=[("codes", str(n)) for n in range(9)]).status_code == 401

    def allowed():
        return "MOCK user"

    app2 = FastAPI()
    app2.include_router(mcp_readonly.make_router(allowed))
    client2 = TestClient(app2)
    monkeypatch.setattr(mcp_readonly, "_status", lambda: {"data_kind": "MOCK", "freshness": "unknown"})
    monkeypatch.setattr(mcp_readonly, "_market", lambda: {"data_kind": "MOCK"})
    monkeypatch.setattr(mcp_readonly, "_quotes", lambda codes: {"data_kind": "MOCK", "codes": codes})
    assert client2.get("/api/mcp/status").json()["data_kind"] == "MOCK"
    assert client2.get("/api/mcp/market").json()["data_kind"] == "MOCK"
    assert client2.get("/api/mcp/quotes", params=[("codes", "600001.SH")]).json()["codes"] == ["600001.SH"]
    assert client2.get("/api/mcp/quotes", params=[("codes", str(n)) for n in range(9)]).status_code == 422
    assert client2.get("/api/mcp/history?kind=industry&minutes=61").status_code == 422


def test_market_uses_only_memory_and_reuses_five_second_cache(monkeypatch):
    import pandas as pd
    from app.strategy import realtime_hub as hub

    calls = []
    rows = [{"ts_code": f"60000{i}.SH", "price": 10.0, "pct_chg": 1.0,
             "inner": 100000, "outer": 200000} for i in range(3)]

    class Snapshot:
        def to_df(self):
            calls.append("copy")
            return pd.DataFrame(rows)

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
    assert first["industry_active_flow"]["rows"][0]["industry"] == "MOCK行业"
    assert first["concept_active_flow"][0]["concept"] == "MOCK概念"
