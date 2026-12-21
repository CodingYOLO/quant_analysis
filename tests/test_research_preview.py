"""Synthetic research scenarios; no supplier or production data is accessed."""

import pandas as pd
import pytest

from app.strategy.realtime_fund import sector_board
from mcp_server.research_preview import summarize_market_research


def _rows(now=1010):
    rows = []
    for i, pct in enumerate((3.0, 4.0, 5.0, -1.0, -2.0, 0.0), start=1):
        buy = i <= 3
        rows.append({"ts_code": f"60000{i}.SH", "name": f"MOCK股票{i}", "ts": now - 2,
                     "price": 10.0, "pct_chg": pct, "inner": 1_000_000 if buy else 3_000_000,
                     "outer": 3_000_000 if buy else 1_000_000, "vol_ratio": 2.0})
    return rows


def _maps():
    industry = {f"60000{i}.SH": ("MOCK科技" if i <= 3 else "MOCK金融") for i in range(1, 7)}
    concepts = {"MOCK算力": {f"60000{i}.SH" for i in range(1, 4)},
                "MOCK银行": {f"60000{i}.SH" for i in range(4, 7)}}
    return industry, concepts


def test_research_reuses_website_sector_caliber_and_bounds_results():
    rows = _rows()
    industry, concepts = _maps()
    history = [(980 + i * 8, {"MOCK科技": 10 + i * 5, "MOCK金融": -10 - i * 5})
               for i in range(4)]
    result = summarize_market_research(rows, industry, concepts, history, now_epoch=1010, top=2)
    expected = sector_board(pd.DataFrame(rows), industry)
    assert result["industry_active_inflow"][0]["net_yi"] == expected[0]["net_yi"]
    assert result["industry_strength"][0]["industry"] == "MOCK科技"
    assert result["concept_strength"][0]["concept"] == "MOCK算力"
    assert result["industry_active_outflow"][0]["industry"] == "MOCK金融"
    assert result["stock_active_buy_leaders"][0]["ts_code"] in {f"60000{i}.SH" for i in range(1, 4)}
    assert result["coverage"]["recent_quote_rows"] == 6
    assert len(result["stock_active_buy_leaders"]) <= 4
    assert result["industry_flow_history"][0]["complete_samples"] is True
    assert "not official main-fund flow" in result["caliber"]
    assert "no pullback or buy signal" in result["notice"]


def test_stale_quotes_and_missing_history_cannot_create_leaders_or_trend():
    rows = _rows()
    industry, concepts = _maps()
    for row in rows:
        row["ts"] = 500
    result = summarize_market_research(rows, industry, concepts, [], now_epoch=1010)
    assert result["coverage"]["recent_quote_rows"] == 0
    assert result["industry_strength"] == []
    assert result["stock_active_buy_leaders"] == []

    rows = _rows()
    gap = [(980 + i * 8, {"MOCK科技": 10 + i * 5} if i != 2 else {}) for i in range(4)]
    result = summarize_market_research(rows, industry, concepts, gap, now_epoch=1010)
    trend = next(row for row in result["industry_flow_history"] if row["industry"] == "MOCK科技")
    assert trend["complete_samples"] is False
    assert trend["change_net_yi"] is None
    assert trend["website_trajectory"]["key"] == "unknown"


def test_research_rejects_unbounded_inputs():
    with pytest.raises(ValueError):
        summarize_market_research([], {}, {}, [], now_epoch=1010, top=11)
    with pytest.raises(ValueError):
        summarize_market_research([], {}, {}, [], now_epoch=1010, max_quote_age_seconds=301)
