"""Isolated current-day snapshot + frozen v45 references. All values are MOCK."""
from datetime import datetime
import os
from types import SimpleNamespace

import pandas as pd
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app import config
from app.data.fullpush.snapshot import MarketSnapshot
from app.strategy import realtime_hub as hub
from app.strategy.screener import _FACTOR_INDEX
from app.web import mcp_readonly as web
from mcp_server.v1 import RULES, validate


def test_static_rules_match_site_and_scope_validation():
    assert RULES == {key: _FACTOR_INDEX[key]["label"] for key in RULES}
    for combination in ({"screen_changes"}, {"screen_count", "screen_changes"},
                        {"screen_candidates", "screen"}, {"screen_count", "screen"}):
        with pytest.raises(ValueError):
            validate(combination)


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    now = datetime(2026, 12, 21, 10, tzinfo=web.SHANGHAI)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    for d in ("factor_table", "tushare_daily"):
        (tmp_path / d).mkdir()
    frame = pd.DataFrame([dict(ts_code=f"60000{i}.SH", name="MOCK", industry="MOCK-industry",
                               close=11, ma20=10., ma60=9., ret5=5., rps120=rps)
                          for i, rps in [(2, 83), (1, 83), (3, None), (4, float("inf")), (5, 78)]])
    path = tmp_path / "factor_table/20261218_v45.parquet"
    frame.to_parquet(path)
    os.utime(path, (now.timestamp()-1000,)*2)
    frame.assign(trade_date="20261218")[["ts_code", "close", "trade_date"]].to_parquet(
        tmp_path / "tushare_daily/20261218.parquet")
    snap = MarketSnapshot()
    snap.update_many([dict(ts_code=c, price=9.99, prev_close=11, ts=now.timestamp()-1, vol=1,
                           name="XD MOCK" if c == "600002.SH" else "MOCK") for c in frame.ts_code])
    snap.update_external([dict(ts_code="600005.SH", price=11.1)])
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(cache_dir=tmp_path))
    monkeypatch.setattr(web, "_WEB_KIND", "MOCK")
    monkeypatch.setattr(web, "datetime", Clock)
    monkeypatch.setattr(web, "_session", lambda _: (True, "20261218"))
    monkeypatch.setattr(web, "_screen_cache", (None, 0., {}))
    monkeypatch.setattr(web, "_status", lambda: dict(data_kind="MOCK", freshness="live",
                                                    market_state="continuous_am"))
    monkeypatch.setattr(hub, "snapshot", lambda: snap)
    return snap


def request(scopes, view, changes=False):
    app = FastAPI()
    app.include_router(web.make_router(lambda: "MOCK", features=scopes))
    return TestClient(app).get("/api/mcp/screen", params=dict(
        keys="rps120_ge70", view=view, changes=changes, limit=3))


def test_scoped_screen_projection_and_reference(scenario):
    detail = request({"screen"}, "detail").json()["screen"]
    assert detail["rows"][0]["rps120"] == 83
    assert request({"screen_count"}, "detail").status_code == 403
    assert request({"screen_candidates"}, "candidates", True).status_code == 403
    count = request({"screen_count"}, "count")
    assert "60000" not in count.text and "MOCK-industry" not in count.text
    stats = count.json()["screen"]["coverage"]
    assert stats["candidate_count"] == stats["complete_rows"] == 3
    candidate = request({"screen_candidates", "screen_changes"}, "candidates", True).json()
    assert candidate["data_kind"] == "MOCK"
    rows = candidate["screen"]["rows"]
    assert [r["ts_code"] for r in rows] == ["600001.SH", "600002.SH", "600005.SH"]
    assert all(set(r) == {"ts_code", "matched", "observation"} for r in rows)
    assert rows[0]["matched"] == ["RPS120≥70"]
    assert [r["observation"]["state"] for r in rows] == ["crossed_below", "unknown", "unknown"]
    assert candidate["screen"]["factor_date"] == "2026-12-18"
    assert rows[0]["observation"]["quote_at_shanghai"].startswith("2026-12-21")
    assert "observation" not in request({"screen_candidates"}, "candidates").text
    assert "observation" not in request({"screen"}, "detail").text


@pytest.mark.parametrize("partition", ["factor_table/20261218_v45", "tushare_daily/20261218"])
def test_count_rechecks_in_place_overwrite_with_identical_metadata(scenario, tmp_path, partition):
    """Simulate a writer preserving inode, length and nanosecond mtime during the TTL."""
    path = tmp_path / (partition + ".parquet")
    frame = pd.read_parquet(path)
    def write(close):
        frame["close"] = close
        frame.to_parquet(path, compression=None, index=False, use_dictionary=False)
    write(11.)
    # Use a valid post-close timestamp relative to the fixture's frozen clock.
    stamp = datetime(2026,12,18,19,30,tzinfo=web.SHANGHAI).timestamp()
    os.utime(path, (stamp,stamp))
    def read():
        return web._screen(["rps120_ge70"], "", "", 3)
    assert read()["available"] and read()["cached"]
    before = path.stat()
    write(12.)
    os.utime(path, ns=(before.st_atime_ns,before.st_mtime_ns))
    after = path.stat()
    assert (after.st_ino, after.st_size, after.st_mtime_ns) == (before.st_ino, before.st_size, before.st_mtime_ns)
    assert not read()["available"]
    write(11.)
    os.utime(path, ns=(before.st_atime_ns,before.st_mtime_ns))
    assert read()["available"]


def test_valid_factor_rewrite_recomputes_count_and_rejects_mid_read_swap(scenario, tmp_path, monkeypatch):
    factor = tmp_path / "factor_table/20261218_v45.parquet"
    frame = pd.read_parquet(factor)
    stamp = factor.stat().st_mtime_ns

    def save(rps):
        frame.loc[frame.ts_code == "600005.SH", "rps120"] = rps
        frame.to_parquet(factor, compression=None, index=False, use_dictionary=False)
        os.utime(factor, ns=(stamp, stamp))

    def query():
        return web._screen_response(["rps120_ge70"], "", "", 1, "count", False)

    save(78.)
    assert query()["screen"]["coverage"]["factor_matches"] == 3
    before = factor.stat()
    save(58.)
    assert factor.stat().st_size == before.st_size and factor.stat().st_ino == before.st_ino
    assert query()["screen"]["coverage"]["factor_matches"] == 2
    signature = web._partition_signature

    def change_first_while_reading_second(path):
        if path.parent.name == "tushare_daily":
            save(78.)
        return signature(path)

    monkeypatch.setattr(web, "_partition_signature", change_first_while_reading_second)
    assert not query()["available"]


def test_aggregate_from_route_passes_closed_day_client_checks(scenario, monkeypatch):
    """All values are synthetic, including the REAL wire-format discriminator."""
    from mcp_server import batch_output

    monkeypatch.setattr(web, "_WEB_KIND", "REAL")
    body = request({"screen_count"}, "count").json()
    result = batch_output.count(body, web.datetime.now(web.SHANGHAI))
    assert result["factor_date"] == "20261218" and not result["live"]
    assert result["complete_rows"] == result["count"] == 3
    assert "60000" not in str(result) and "matched" not in result
