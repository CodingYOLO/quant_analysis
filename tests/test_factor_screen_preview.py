"""MOCK-only acceptance for read-only factor cache screening."""

from pathlib import Path

import pandas as pd
import pytest

from mcp_server.factor_screen_preview import load_existing_factor_cache, screen_factor_frame


def _frame():
    return pd.DataFrame([
        {"ts_code": "600001.SH", "name": "MOCK强势", "industry": "MOCK科技",
         "rps120": 85, "ret5": 5, "ma20": 10, "ma60": 9, "close": 10.5,
         "sector_strong": True, "low20": 8},
        {"ts_code": "600002.SH", "name": "MOCK远离均线", "industry": "MOCK科技",
         "rps120": 80, "ret5": 4, "ma20": 10, "ma60": 9, "close": 12,
         "sector_strong": True, "low20": 8},
        {"ts_code": "600003.SH", "name": "MOCK弱势", "industry": "MOCK金融",
         "rps120": 35, "ret5": -3, "ma20": 10, "ma60": 11, "close": 9,
         "sector_strong": False, "low20": 8},
    ])


def test_exact_cache_read_only_and_site_factor_condition(tmp_path: Path):
    folder = tmp_path / "factor_table"
    folder.mkdir()
    path = folder / "20261218_v45.parquet"
    _frame().to_parquet(path)
    before = {p.name: p.stat().st_size for p in folder.iterdir()}
    frame, meta = load_existing_factor_cache(tmp_path, as_of_date="20261221",
                                             selected_keys=["sector_strong"])
    assert meta["available"] is True and meta["factor_date"] == "2026-12-18"
    assert meta["row_count"] == 3 and meta["cache_hit_only"] is True
    result = screen_factor_frame(frame, [], factor_date=meta["factor_date"],
                                 now_epoch=1000, mode="factor", selected_keys=["sector_strong"])
    assert result["coverage"]["factor_matches"] == 2
    assert {row["ts_code"] for row in result["rows"]} == {"600001.SH", "600002.SH"}
    assert all(row["live_price"] is None for row in result["rows"])
    assert before == {p.name: p.stat().st_size for p in folder.iterdir()}


def test_pullback_requires_fresh_quote_and_prior_close_trend():
    frame = _frame()
    live = [{"ts_code": "600001.SH", "price": 10.1, "pct_chg": 1.0, "ts": 998},
            {"ts_code": "600002.SH", "price": 12.1, "pct_chg": 2.0, "ts": 998},
            {"ts_code": "600003.SH", "price": 10.0, "pct_chg": 0.5, "ts": 998}]
    result = screen_factor_frame(frame, live, factor_date="2026-12-18",
                                 now_epoch=1000, mode="pullback", industry="MOCK科技")
    assert result["record_count"] == 1
    assert result["rows"][0]["ts_code"] == "600001.SH"
    assert result["rows"][0]["distance_to_ma20_pct"] == 1.0
    stale = screen_factor_frame(frame, live, factor_date="2026-12-18",
                                 now_epoch=1400, mode="pullback")
    assert stale["record_count"] == 0
    assert stale["coverage"]["recent_snapshot_rows"] == 0


def test_cache_miss_unknown_key_and_sector_membership_are_explicit(tmp_path: Path):
    frame, meta = load_existing_factor_cache(tmp_path, as_of_date="20261221")
    assert frame is None and meta["reason"] == "no existing versioned factor cache"
    with pytest.raises(ValueError):
        load_existing_factor_cache(tmp_path, as_of_date="20261221", selected_keys=["not_a_factor"])
    result = screen_factor_frame(_frame(), [], factor_date="2026-12-18", now_epoch=1000,
                                 mode="factor", selected_keys=["sector_strong"],
                                 members={"600001.SH"})
    assert result["record_count"] == 1
    assert result["rows"][0]["ts_code"] == "600001.SH"
