"""Isolated report interpretation and regime tests. Never query a feed or send mail."""
import math

import pandas as pd
import pytest

from app.data.northbound import daily_amounts, describe
from app.nodes import a_market_gate as gate, e_report
from app.notify.summary import build_pre_market_summary
from app.state import MarketRegime, PipelineState


def data(day, value):
    return pd.DataFrame({"trade_date":[day], "north_money":[value]})


@pytest.mark.parametrize("day,value,want", [
    ("20240816", -500, (-500,None)), ("20240819", 500, (None,500)),
    ("20240819", 0, (None,0)), ("20240819", -500,(None,None)),
    ("20240819", math.inf,(None,None)), ("20240819", math.nan,(None,None)),
    ("20240819", True,(None,None)), ("20241301", 500,(None,None)),
])
def test_semantic_break(day,value,want):
    assert daily_amounts(data(day,value),day) == want


def test_bad_partition():
    df = data("20250102", 10)
    for bad in (None,pd.DataFrame(),df,pd.concat([df,df])):
        assert daily_amounts(bad,"20250103") == (None,None)
    assert daily_amounts(pd.concat([df,df]),"20250102") == (None,None)
    assert describe(-500,None)[0] == "净额 -5.00 亿元"
    assert describe(None,500)[0] == "成交额 5.00 亿元"


def test_regime_cannot_infer_buying_from_turnover():
    opts = (130,4,200,5000,.77,True,True)
    assert gate._determine_regime(*opts,100)[0] == "主升"
    assert gate._determine_regime(*opts,None)[0] == "升温"
    assert gate._determine_regime(*opts,-12)[0] == "升温"
    assert gate._calc_emotion_score(100,25,.5,5,None) == 50
    assert gate._calc_emotion_score(100,25,.5,5,0) == 45
    assert gate._calc_emotion_score(100,25,.5,5,5000) == 55
    assert gate._calc_emotion_score(200,0,1,10,None) == 100


def test_full_pipeline_gate_no_buy_signal(monkeypatch):
    trade_date = "20250103"
    class Offline:
        def get_daily(self,d):
            return pd.DataFrame(dict(pct_chg=[10.0]*125))
        def get_daily_basic(self,d):
            return pd.DataFrame()
        def get_stock_basic(self):
            return pd.DataFrame()
        def get_north_flow(self,d):
            return data(d,self.amount)
    monkeypatch.setattr(gate, "_estimate_consecutive_high",lambda *a:5)
    monkeypatch.setattr(gate, "_calc_pct_above_ma",lambda *a,**k:.75)
    monkeypatch.setattr(gate, "_calc_index_ma_status",lambda *a:(True,True))
    monkeypatch.setattr("app.nodes.quick_report._count_limit_moves",lambda *a:(125,1))
    src = Offline()
    seen = set()
    for val in (0, 1, 1000000):
        src.amount = val
        regime = gate._calc_market_regime(trade_date, src)
        assert regime.north_net_million is None and regime.north_turnover_million == val
        seen.add((regime.label,regime.emotion_score))
        assert regime.label == "升温"
    assert len(seen)==1


@pytest.mark.parametrize("turnover", [None,0,100000])
def test_report_and_summary(turnover):
    m=MarketRegime(north_turnover_million=turnover)
    lines=[]
    e_report._append_market_section(lines,m)
    state=PipelineState(trade_date="20250102",market_regime=m)
    _, short=build_pre_market_summary(state)
    long="\n".join(lines)
    assert "按其余四项" in long
    for text in (long, short):
        assert ("未核实" if turnover is None else "成交额") in text
        assert "净流入" not in text and "净流出" not in text
