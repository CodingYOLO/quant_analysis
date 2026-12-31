"""离线回归。所有输入均为合成的边界样例，不读取真实账户或发起请求。"""
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from jinja2 import Environment, FileSystemLoader

from app.strategy import concept_flow, industry_flow
from app.strategy.flow_watch import attach_watch

TEMPLATES = Path(__file__).parents[1] / "app/web/templates"
TODAY, PRIOR = "20250210", "20250207"


def evaluate(net, prev, price, up=3, time=None):
    row = dict(industry="样本", price_ok=True, flow_ok=True, main_flow=net, pct_chg=price,
               up=up, count=4)
    attach_watch([row], TODAY, {"样本": prev}, PRIOR, as_of=time)
    return row["watch"]


@pytest.mark.parametrize("net,prev,price,state,group", [
    (3, 2, 1, "流入增加", "focus"), (2, 2, 1, "两日净流入", "focus"),
    (1, 2, 1, "流入减少", "wait"), (2, 1, -1, "流入增加", "wait"),
    (-1, -5, -1, "流出收窄", "repair"), (-2, -5, 1, "流出收窄", "risk"),
    (-5, -2, 1, "流出扩大", "risk"), (1, -2, 1, "由负转正", "repair"),
    (-1, 2, 1, "由正转负", "risk"), (0, -1, 1, "净额约为零", "wait"),
    (1, 0, 1, "前值约为零", "repair"), (2, None, 1, "前值待核", "unknown"),
])
def test_comparison(net, prev, price, state, group):
    watch = evaluate(net, prev, price)
    assert (watch["state"], watch["group"]) == (state, group)


def test_breadth_and_time():
    assert evaluate(3, 2, 1, 2)["group"] == "wait"
    assert evaluate(3, 2, 1, time=datetime(2025, 2, 10, 14, 59))["group"] == "unknown"
    assert evaluate(3, 2, 1, time=datetime(2025, 2, 10, 15, 1))["group"] == "focus"
    rows = [dict(industry=key, price_ok=True, flow_ok=True, main_flow=2, pct_chg=1,
                 up=n, count=5) for key, n in zip("甲乙", [3, 5])]
    meta = attach_watch(rows, TODAY, {"甲": 1, "乙": 1}, PRIOR)
    assert meta["up"] == 8 and meta["sample"] == 10
    assert [r["watch"]["group"] for r in rows] == ["wait", "focus"]


class Source:
    def __init__(self, issue):
        self.calls = []
        self.issue = issue
        self._ts = SimpleNamespace(_api=self)

    def get_stock_basic(self):
        return pd.DataFrame(dict(ts_code=list("abcdef"), industry=list("甲甲甲乙乙乙"),
                                 name=list("abcdef")))

    def get_trade_cal(self, *_):
        return pd.DataFrame(dict(is_open=[1, 1], cal_date=[PRIOR, TODAY]))

    def get_daily(self, date):
        self.calls.append(("daily", date))
        return pd.DataFrame(dict(ts_code=list("abcdef"), trade_date=date, pct_chg=[1, 2, 3, 2, -1, -1]))

    def get_money_flow(self, date):
        self.calls.append(("flow", date))
        df = pd.DataFrame(dict(ts_code=list("abcdef"), trade_date=date,
                               buy_elg_amount=10000 if date == TODAY else 5000,
                               buy_lg_amount=0, sell_elg_amount=0, sell_lg_amount=0))
        if date == TODAY:
            if self.issue == "missing":
                return df.iloc[1:]
            if self.issue == "column":
                return df.drop(columns=["sell_lg_amount"])
            if self.issue == "duplicate":
                return pd.concat([df, df.iloc[:1]])
            if self.issue == "partial":
                df.loc[0, "buy_lg_amount"] = None
            if self.issue == "day":
                df.loc[0, "trade_date"] = PRIOR
        return df

    def moneyflow_cnt_ths(self, trade_date):
        self.calls.append(("concept", trade_date))
        now = trade_date == TODAY
        return pd.DataFrame(dict(ts_code=["a", "b", "c", "d", "e", "f", "f"], trade_date=trade_date,
                                 pct_change=1, company_num=[30, 20, 50, 10, 3, 10, 10],
                                 name=["甲方向", "乙方向" if now else "旧名", "高股息", "丁方向", "小样本", "重复", "重复"],
                                 net_amount=[2, 2, 3, None, 1, 2, 3] if now else [1]*7))


@pytest.mark.parametrize("issue", ["normal", "missing", "duplicate", "partial", "column", "day"])
def test_industry_pairing_without_extra_calls(monkeypatch, issue):
    source = Source(issue)
    monkeypatch.setattr(industry_flow, "CompositeProvider", lambda: source)
    d = industry_flow.build_industry_dashboard(TODAY)
    json.dumps(d, allow_nan=False)
    rows = {r["industry"]: r for r in d["rows"]}
    assert rows["甲"]["watch"]["group"] == ("focus" if issue == "normal" else "unknown")
    assert rows["乙"]["watch"]["group"] == ("unknown" if issue == "column" else "wait")
    assert source.calls == [(k, d) for d in (TODAY, PRIOR) for k in ("daily", "flow")]


def test_concepts_are_code_name_pairs(monkeypatch):
    source = Source(None)
    monkeypatch.setattr(concept_flow, "CompositeProvider", lambda: source)
    d = concept_flow.build_concept_dashboard(TODAY)
    json.dumps(d, allow_nan=False)
    rows = {r["code"]: r["watch"]["group"] for r in d["rows"]}
    assert rows == dict(a="focus", b="unknown", c="excluded", d="unknown", e="excluded", f="unknown")
    assert d["review"]["breadth"] is None and d["review"]["paired"] == 1
    assert source.calls == [("concept", TODAY), ("concept", PRIOR)]


@pytest.mark.skipif(not shutil.which("node"), reason="需要本地 Node 校验前端脚本")
@pytest.mark.parametrize("page", ["industry", "concept", "learn", "demons"])
def test_compiled_pages(page):
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True)
    html = env.get_template(page + ".html").render(page=page)
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert scripts
    for script in scripts:
        subprocess.run(["node", "--check"], input=script, text=True, check=True)
    if page in ("industry", "concept"):
        guide = next(s for s in scripts if "const flowWatch" in s)
        assert "fetch(" not in guide and "innerHTML" not in guide


def test_expanding_cash_but_fewer_members_advance():
    row = dict(industry="演示", price_ok=True, flow_ok=True, main_flow=2, pct_chg=1, count=4, up=3)
    attach_watch([row], TODAY, {"演示": 1}, PRIOR, prior_sample={"演示": (5, 5)})
    assert row["watch"]["group"] == "wait"
    assert row["watch"]["breadth_change"] == -25


def test_concept_price_lag_no_assumed_breadth():
    row = dict(code="a", concept="方向", flow_ok=True, price_ok=True, net_amount=2, pct_chg=1)
    key = ("a", "方向")
    result = attach_watch([row], TODAY, {key: 1}, PRIOR, theme=True, prior_price={key: 3})
    assert "涨幅收窄" in row["watch"]["reason"]
    assert result["breadth"] is None and "breadth_change" not in row["watch"]


def test_concept_history_symbol_change(monkeypatch):
    from app.data import cache
    dates = ["20250204", "20250205", "20250206", PRIOR, TODAY]
    source = Source(None)
    source.get_daily_basic = lambda d: None
    monkeypatch.setattr(concept_flow, "_recent_trade_dates", lambda *_: dates)
    monkeypatch.setattr(concept_flow, "_concept_member_codes_wide", lambda _: {"甲方向": ["a"]})
    monkeypatch.setattr(concept_flow, "_concept_structure_map", lambda _: {})
    def cached(_, day, fetch):
        return pd.DataFrame(dict(trade_date=day, ts_code=["a", "other" if day==dates[2] else "b"],
                                 net_amount=1, pct_change=1, name=["甲方向", "乙方向"], company_num=8))
    monkeypatch.setattr(cache, "cached_daily", cached)
    recs = concept_flow.build_concept_persistent_flow(TODAY, window=5, provider=source)["rows"]
    assert {r["concept"]: r["watch_code"] for r in recs} == {"甲方向": "a", "乙方向": None}


@pytest.mark.parametrize("partial", [True, False])
def test_exchange_gap_requires_uniform_scope(monkeypatch, partial):
    codes = ["a.SH","b.SZ","c.SH","d.BJ","e.BJ","f.BJ"]
    class Mixed(Source):
        def get_stock_basic(self):
            return pd.DataFrame(dict(ts_code=codes, name=list("甲乙丙丁戊己"), industry="甲"))
        def get_daily(self, date):
            return pd.DataFrame(dict(ts_code=codes, trade_date=date, pct_chg=[1, 2, 3, 4, 5, 6]))
        def get_money_flow(self,date):
            end = len(codes) if date==TODAY else (4 if partial else 3)
            return pd.DataFrame(dict(ts_code=codes[:end], trade_date=date, buy_elg_amount=10000,
                                     sell_elg_amount=0, buy_lg_amount=0, sell_lg_amount=0))
    monkeypatch.setattr(industry_flow, "CompositeProvider", lambda: Mixed(None))
    d = industry_flow.build_industry_dashboard(TODAY)
    assert d["rows"][0]["main_flow"] == 6 and d["rows"][0]["count"] == 6
    watch = d["rows"][0]["watch"]
    if partial:
        assert not d["review"]["hs_only"] and watch["group"]=="unknown"
    else:
        assert d["review"]["hs_only"] and d["review"]["omitted_bj"] == 3
        assert watch["prior"] == watch["aligned"]["main_flow"] == 3
        assert watch["state"]=="两日净流入" and watch["aligned"]["pct_chg"] == 2
    assert ".BJ" not in json.dumps(d)


def test_exchange_gaps_do_not_create_opportunity(monkeypatch):
    source = Source(None)
    source.get_money_flow = lambda _: pd.DataFrame()
    monkeypatch.setattr(industry_flow, "CompositeProvider", lambda: source)
    d = industry_flow.build_industry_dashboard(TODAY)
    assert d["review"]["paired"] == 0
    assert all(r["watch"]["aligned"]["main_flow"] is None for r in d["rows"])
