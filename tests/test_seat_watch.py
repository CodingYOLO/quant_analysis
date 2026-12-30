"""营业部观察只用离线合同样本，不访问行情或登录数据。"""
import json

import pandas as pd

from app.strategy import seat_watch as sw, lhb_inst

DAY = "20240815"


def row(seat="杭州上塘路测试营业部", **kwargs):
    return {"trade_date": DAY, "ts_code": "600000.SH", "exalter": seat, "reason": "日涨幅",
            "buy": 1200000, "sell": 1000000, "net_buy": 200000, "side": "0", **kwargs}


def watch(*rows):
    found = sw.seat_watch(pd.DataFrame(rows), DAY, {}, {}, lambda _: True)
    json.dumps(found, allow_nan=False)
    return found


def test_no_mixing_or_double_count():
    a = row("机构专用", buy=0, net_buy=-1000000)
    b = row(reason="连续三个交易日累计涨幅", buy=3000000, net_buy=2000000)
    s = watch(row(), row(side="1"), row(reason="日振幅"), a, {**a, "side":"1"}, b,
              row(reason="原因未披露"))
    assert s["stocks"] == 1 and s["duplicates"] == 3
    i = {r["period"]: r for r in s["items"]}
    assert len(i) == 3
    assert i["day"]["hot"]["net"] == 200000 and i["day"]["inst"] == -1000000
    assert i["window"]["hot"]["net"] == 2000000 and i["window"]["inst"] is None
    assert len(i["day"]["reasons"]) == 2


def test_unknown_is_not_zero():
    s = watch(row(sell=None, net_buy=1200000))
    x = s["items"][0]
    assert x["hot"]["sell"] is None and x["hot"]["net"] == 1200000
    assert x["inst"] is None and x["inst_count"] == 0
    assert watch(row(net_buy=None))["items"][0]["hot"]["net"] == 200000
    assert watch(row(sell=None, net_buy=None))["items"][0]["hot"]["net"] is None
    assert watch(row(net_buy=-200000))["items"][0]["conflict"]
    assert watch(row(), row("机构专用"), row("机构专用"))["items"][0]["conflict"]


def test_scope_and_date_guards():
    assert not watch(row(), row(trade_date="20240816"))["available"]
    assert not watch()["available"]
    assert not watch(row(ts_code="113001.SH"), row(ts_code="159001.SZ"))["items"]
    assert not watch(row("机构专用"), row("普通营业部"))["items"]
    assert not sw.seat_watch(pd.DataFrame([row()]),DAY,{}, {},lambda _:False)["stocks"]
    assert watch(row(ts_code="302001.SZ"))["stocks"] == 1


def test_not_limited_to_inst_top_or_extra_call():
    class Provider:
        calls = 0
        def get_lhb_inst(self, date):
            assert date == DAY
            self.calls += 1
            return pd.DataFrame([row(), row("机构专用", ts_code="600001.SH", buy=3000000, net_buy=2000000)])

        def get_stock_basic(self):
            return pd.DataFrame([{"ts_code": "600000.SH","name":"样本甲","industry":"电子"}])
    p = Provider()
    r = lhb_inst.build_inst_board(p, DAY, top=1)
    assert len(r["buys"])==1 and r["buys"][0]["ts_code"]=="600001.SH"
    assert r["seat_watch"]["items"][0]["name"]=="样本甲" and p.calls==1


def test_secondary_failure_preserves_original(monkeypatch):
    class Provider:
        def get_lhb_inst(self, date):
            return pd.DataFrame([row("机构专用", buy=3000000, net_buy=2000000)])
    def fail(*a):
        raise KeyError
    monkeypatch.setattr(sw, "seat_watch", fail)
    r = lhb_inst.build_inst_board(Provider(), DAY)
    assert not r["seat_watch"]["available"] and len(r["buys"]) == 1
