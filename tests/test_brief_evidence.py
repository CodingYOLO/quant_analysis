"""Offline session, coverage, missing-data and daily-brief boundaries."""
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from app.nodes import quick_report as q, brief_evidence as b


def test_day_comparison_excludes_current_and_never_bridges_gap(monkeypatch):
    daily = pd.DataFrame({"amount": [100000, 200000], "pct_chg": [2, None]})
    def read(a, folder, d, attrs, minimum):
        if d == "14":
            raise ValueError
        return pd.DataFrame({"amount": [200000]})
    monkeypatch.setattr(b, "fixed_table", read)
    text = "\n".join(b._activity(SimpleNamespace(days=list(map(str, range(21)))), daily))
    assert "1/2" in text and "2.0亿" in text and "+50.0%" in text and "此前20日均额不可比" in text
    assert "成交额数据不全" in b._activity(None, daily.assign(amount=None))[-1]


def test_common_sector_sample_and_examples():
    stocks = pd.DataFrame({"ts_code": list("abcd"), "name": list("甲乙丙丁"), "industry": ["示例"]*4,
                           "pct_chg": [1, 2, -1, 0], "rps120": [99, 90, 69, 90], "ma20": [10,10,10,10],
                           "close": [9,11,13,12], "amount": [1000,2000,3000,4000]})
    paired = pd.DataFrame({"d1": [-1,-1], "d2": [1,1], "d3": [1,-2]}, index=["b", "d"])
    text = "\n".join(b._sectors(stocks, paired))
    assert "50.0%" in text and "匹配2只" in text and "-2.00、+2.00、-1.00" in text
    result = b._examples(stocks, paired)
    assert len(result) == 2 and "共2只" in result[0] and "丁(d)" in result[1]
    assert "大单资金缺失" in "\n".join(b._sectors(stocks, pd.DataFrame()))


def test_reject_wrong_session(monkeypatch, tmp_path):
    now = datetime(2025, 1, 6, 9, tzinfo=b.SHANGHAI)
    for opened, day, session in [(False,"20250103","pre"),(True,"20250103","post"),
                                  (True,"20250106","pre"),(None,None,"mid")]:
        monkeypatch.setattr(b, "cached_session", lambda *_:(opened,day))
        assert "未核实" in b.close_context(tmp_path,"20250106", session, now=now)
    assert not b.close_context(tmp_path, "20250105", "pre", now=now)


def flow(day):
    return pd.DataFrame(dict(ts_code=list("abc"), trade_date=day, buy_elg_amount=[10000]*3,
                             sell_elg_amount=0, buy_lg_amount=0, sell_lg_amount=0))


@pytest.mark.parametrize("bad", ["date","missing","partial","dup","none","ok"])
def test_sector_three_day_coverage(monkeypatch, bad):
    dates = ["20250106","20250107","20250108"]
    monkeypatch.setattr(q,"_recent_trade_dates",lambda *a,**kw:dates)
    daily = pd.DataFrame({"ts_code":list("abc"),"pct_chg":[1.,-1.,0.]})
    calls = []
    def get(d):
        calls.append(d)
        f = flow(d)
        if d == dates[0]:
            if bad == "date":
                return f.assign(trade_date=dates[1])
            if bad == "missing":
                return None
            if bad == "partial":
                return f.iloc[:-1]
            if bad == "dup":
                return pd.concat([f,f])
        return f
    cur = None if bad == "none" else flow(dates[-1])
    text = q._sector_panorama(dates[-1], SimpleNamespace(get_money_flow=get),daily,cur,dict.fromkeys("abc","示例"),{})
    assert dates[-1] not in calls
    assert "nan" not in text.lower() and "🔥加速" not in text and "📈持续" not in text
    if bad == "ok":
        assert "3日+9.00亿" in text
    elif bad == "none":
        assert "主力待核实" in text and "评分50" not in text
    else:
        assert "3日待核实" in text


@pytest.mark.parametrize("mode", ["pre","mid","post"])
def test_prompt_delivery_no_real_calls(monkeypatch, mode):
    import app.llm.client as client
    calls = []
    def chat(messages, **kw):
        calls.append((messages,kw))
        return "> 💡 **今日一句话摘要：**先核实样本"
    monkeypatch.setattr(client, "LLMClient", lambda: SimpleNamespace(chat=chat))
    monkeypatch.setattr(q, "_fetch_market_data",lambda d:"收盘数据")
    result = q._generate_analysis(mode,"测试","时间",pd.DataFrame(),"20250106", evidence="上期证据")
    assert "先核实样本" == q._headline(result)
    assert len(calls) == 1 and calls[0][1]["max_tokens"] == 6000
    prompt = calls[0][0][1]["content"]
    assert "上期证据" in prompt and "今日一句话摘要" in prompt and "精选3只" not in prompt
    assert ("收盘数据" in prompt) == (mode == "post")


def test_no_news_does_not_add_model_calls(monkeypatch,tmp_path):
    monkeypatch.setattr(q, "get_settings", lambda:SimpleNamespace(report_dir=tmp_path))
    for name in ("_fetch_notices","_fetch_research_reports","_fetch_web_news"):
        monkeypatch.setattr(q,name,lambda *args:"")
    monkeypatch.setattr(q,"_fetch_news",lambda *args:pd.DataFrame())
    monkeypatch.setattr(q,"_cached_evidence",lambda *args:"基准交易日 测试\n有效样本")
    monkeypatch.setattr(q,"_generate_analysis",lambda *a,**k:pytest.fail("unexpected model"))
    _, title, body = q.build_quick_report("pre")
    assert "收盘数据核对" in title and "有效样本" in body
