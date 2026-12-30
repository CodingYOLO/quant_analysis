"""北向同日、同单位及断点的跨页面/盘后合同。"""
from pathlib import Path

import pandas as pd
import pytest

from app.nodes.post_market import _append_market_summary
from app.state import MarketRegime, PipelineState
from app.strategy.fund_triangle import build_fund_triangle


class Cached:
    def __init__(self, frame):
        self.frame = frame
        self.calls = 0

    def get_north_flow(self, day):
        self.calls += 1
        if isinstance(self.frame, Exception):
            raise self.frame
        return self.frame

    def get_lhb_inst(self, day):
        return pd.DataFrame()

    def get_money_flow(self, day):
        return pd.DataFrame()


def both(day, frame):
    source = Cached(frame)
    rows = build_fund_triangle(source, day, {"A": 1., "B": -1.})
    assert source.calls == 1
    lines = []
    _append_market_summary(lines, PipelineState(trade_date=day, market_regime=MarketRegime()), source)
    text = next(line for line in lines if line.startswith("| 北向"))
    return rows["A"], rows["B"], text


@pytest.mark.parametrize("day,value,score,fragment", [
    ("20240816", -120, 62, "净额 -1.20 亿元"),
    ("20240816", 0, 65, "净额为零"),
    ("20240816", 100, 68, "净额 +1.00 亿元"),
    ("20240819", 123456, 65, "成交额 1,234.56 亿元"),
    ("20240819", 0, 65, "成交额 0.00 亿元"),
    ("20240819", -1, 65, "未核实"),
])
def test_break_and_units(day, value, score, fragment):
    a, b, text = both(day, pd.DataFrame({"trade_date": [day], "north_money": [value]}))
    assert a.consistency == score and b.consistency == score - 30
    assert fragment in text and fragment in a.north_description
    if day == "20240819":
        assert a.north_market_yi is None and "不计分" in a.north_description
        assert "净" not in text
    else:
        assert a.north_turnover_yi is None and a.north_market_yi == value / 100


@pytest.mark.parametrize("data", [
    None, RuntimeError(), pd.DataFrame({"north_money": [1]}),
    pd.DataFrame({"trade_date": ["20240816"], "north_money": [200]}),
    pd.DataFrame({"trade_date": ["20240819"]*2, "north_money": [200, 200]}),
    pd.DataFrame({"trade_date": ["20240819"], "north_money": [float("inf")]}),
])
def test_missing_is_unknown(data):
    a, b, text = both("20240819", data)
    assert a.north_turnover_yi is a.north_market_yi is None
    assert "未核实" in text and "未核实" in b.north_description
    assert a.consistency == 65 and b.consistency == 35


@pytest.mark.parametrize("changes,expected", [
    ({}, "净额为零"), ({"buy_lg_amount":[None,None]}, "缺失"),
    ({"buy_lg_amount":[10000,None]}, "+1.00 亿元 · 净流入 · 有效 1/2"),
    ({"ts_code":["A","A"]}, "缺失"), ({"trade_date":["20240819","20240816"]}, "缺失"),
])
def test_market_amount_coverage(changes, expected):
    frame = dict(ts_code=["A","B"], trade_date=["20240819"]*2, buy_elg_amount=[0,0],
                 sell_elg_amount=[0,0], buy_lg_amount=[0,0], sell_lg_amount=[0,0])
    provider = Cached(None)
    provider.get_money_flow = lambda _: pd.DataFrame({**frame, **changes})
    lines = []
    _append_market_summary(lines, PipelineState(trade_date="20240819", market_regime=MarketRegime()), provider)
    assert expected in next(line for line in lines if "超大单净额估算" in line)


def test_templates_do_not_sign_nullable_turnover():
    for page in ("stockpool", "stock360"):
        source = (Path("app/web/templates") / f"{page}.html").read_text()
        assert "north_description" in source and "north_market_yi" not in source
        assert "三源一致性" not in source
