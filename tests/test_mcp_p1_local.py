"""P1 preview uses only synthetic bars and a temporary local cache."""

import pandas as pd
import pytest

from app.factors import core as factors
from app.strategy.mcp_p1_local import (
    batch_local_indicators, build_local_kline, exact_cache_bars,
)


def mock_daily(n=90):
    dates = pd.bdate_range("2026-01-01", periods=n)
    return pd.DataFrame({"trade_date": dates.strftime("%Y%m%d"),
                         "open": [10 + i * 0.1 for i in range(n)],
                         "high": [10.3 + i * 0.1 for i in range(n)],
                         "low": [9.8 + i * 0.1 for i in range(n)],
                         "close": [10.1 + i * 0.1 for i in range(n)],
                         "vol": [1000 + i for i in range(n)]})


def test_stock_dwm_reuses_existing_formulas_and_bounds_output():
    daily = mock_daily()
    d = build_local_kline("600001.SH", "stock", daily, None,
                          frequency="D", adjustment="none", output_bars=20,
                          closed_through=str(daily["trade_date"].iloc[-1]))
    assert d["data_kind"] == "MOCK" and d["record_count"] == 20
    assert d["last_bar_closed"] is True
    assert d["indicators"]["ma"]["ma20"] == round(float(factors.ma(daily["close"], 20).iloc[-1]), 4)
    assert d["indicators"]["macd_12_26_9"]["hist"] == round(
        float(factors.macd(daily["close"])["hist"].iloc[-1]), 4)
    assert d["indicators"]["boll_20_2"]["upper"] > d["indicators"]["boll_20_2"]["mid"]
    for freq in ("W", "M"):
        result = build_local_kline("600001.SH", "stock", daily, None,
                                   frequency=freq, adjustment="none", output_bars=120)
        assert result["record_count"] < len(daily)
        assert result["last_bar_closed"] is False
        assert result["period_close_note"]


def test_qfq_requires_complete_factors_and_etf_requires_verified_factor_source():
    daily = mock_daily(60)
    factors_frame = pd.DataFrame({"trade_date": daily["trade_date"],
                                  "adj_factor": [1.0] * 30 + [2.0] * 30})
    result = build_local_kline("600001.SH", "stock", daily, factors_frame,
                               frequency="D", adjustment="qfq", output_bars=60)
    assert result["bars"][0]["close"] == round(float(daily["close"].iloc[0]) / 2, 4)
    with pytest.raises(ValueError, match="coverage incomplete"):
        build_local_kline("600001.SH", "stock", daily, factors_frame.iloc[:-1],
                          frequency="D", adjustment="qfq")
    with pytest.raises(ValueError, match="ETF adjustment"):
        build_local_kline("510300.SH", "ETF", daily, factors_frame,
                          frequency="D", adjustment="qfq")
    etf = build_local_kline("510300.SH", "ETF", daily, None,
                            frequency="W", adjustment="none")
    assert etf["data_kind"] == "MOCK" and etf["asset_type"] == "ETF"


def test_batch_preserves_missing_and_rejects_unbounded_requests():
    daily = mock_daily()
    calls = []
    def loader(symbol):
        calls.append(symbol)
        return ("ETF", None, None) if symbol == "510300.SH" else ("stock", daily, None)

    result = batch_local_indicators(["600001.SH", "510300.SH"], loader,
                                    frequency="D", adjustment="none")
    assert result["data_kind"] == "MOCK" and calls == ["600001.SH", "510300.SH"]
    assert result["rows"][1]["available"] is False
    with pytest.raises(ValueError):
        batch_local_indicators(["600001.SH"] * 6, loader, frequency="D", adjustment="none")
    assert len(calls) == 2


def test_exact_stock_cache_only_reads_existing_files(tmp_path):
    daily = mock_daily(5)
    first, adj = exact_cache_bars(tmp_path, "600001.SH", "20260101", "20260131", adjustment="none")
    assert first is None and adj is None
    path = tmp_path / "tushare_stock_daily" / "600001.SH_20260101_20260131.parquet"
    path.parent.mkdir()
    daily.to_parquet(path, index=False)
    first, adj = exact_cache_bars(tmp_path, "600001.SH", "20260101", "20260131", adjustment="none")
    assert len(first) == 5 and adj is None
    assert sorted(p.name for p in path.parent.iterdir()) == [path.name]
    with pytest.raises(ValueError, match="not an ETF"):
        exact_cache_bars(tmp_path, "510300.SH", "20260101", "20260131", adjustment="none")
