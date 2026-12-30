"""System pools only. Exercise arithmetic, selection time, loss accounting and cache integrity."""
from collections import Counter, namedtuple
from datetime import datetime
import json
import sqlite3

import pandas as pd
import pytest

from app.backtest import closing_audit as ca

Bar = namedtuple("Bar", [*ca.FIELDS, "adj_factor"])
DAYS = ["20260202", "20260203", "20260204", "20260205", "20260206", "20260209",
        "20260210", "20260211", "20260212", "20260213", "20260224"]
NOW = datetime(2026, 2, 25, 20, tzinfo=ca.SHANGHAI)


def bar(close=10., prev=10., vol=100.):
    return Bar(10., max(close,10.)+1, min(close,10.)-1, close, vol, prev, 0., 1.)


def row(**kwargs):
    return dict(dict(run_date=DAYS[5], ts_code="A", created_at="2026-02-09 19:30:05",
                     strategies='["breakout","theme_pick"]', focus_score=75., is_focus=1, close=11.), **kwargs)


def test_same_day_timestamp_and_strategy_integrity():
    bad = Counter()
    rows = [row(),row(ts_code="B",created_at="2026-02-09 14:59:00"),
            row(ts_code="C",created_at="2026-02-10 12:00:00"),
            row(ts_code="D",created_at="2026-02-09 25:00:00"),
            row(ts_code="E",strategies='["unknown"]'),row(ts_code="F"),row(ts_code="F"),
            row(ts_code="G",run_date="20260207"), row(ts_code="H",focus_score=None)]
    signals = ca._signals(rows, DAYS, NOW, bad)
    assert signals == {DAYS[5]:[(row(),["breakout","theme_pick"])]}
    assert bad == {"outside_close":3,"session_or_duplicate":3,"invalid_signal":2}


def test_db_read_only_no_private_columns_or_wal(tmp_path):
    db = tmp_path/"strategy.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE stock_pool(run_date,created_at,ts_code,strategies,is_focus,focus_score,close)")
        conn.execute("INSERT INTO stock_pool VALUES(:run_date,:created_at,:ts_code,:strategies,:is_focus,:focus_score,:close)",row())
    conn.close()
    original = db.read_bytes()
    rows, _ = ca._pool_rows(db, DAYS[0], DAYS[-1])
    assert dict(rows[0]) == row() and db.read_bytes() == original
    assert not ca._pool_rows(db, DAYS[0], DAYS[2])[0]
    (tmp_path/"strategy.db-wal").write_bytes(b"busy")
    with pytest.raises(ValueError, match="未合并"):
        ca._pool_rows(db,DAYS[0],DAYS[-1])


def test_split_and_drawdown_at_close():
    bars = [bar(12),bar(11)._replace(open=11.), bar(5)._replace(open=5.,low=4.,high=6.,adj_factor=2.)]
    status, result = ca._path(bars)
    assert status == "ok"
    assert result == pytest.approx((0.,-20.,-100/6))


@pytest.mark.parametrize("bad", [None,bar(vol=0),bar()._replace(adj_factor=float("nan")),
                                 bar()._replace(high=8),bar()._replace(low=0)])
def test_cannot_jump_missing_day(bad):
    assert ca._path([bar(), bad, bar()]) == ("gap",None)


def test_fixed_entry():
    assert ca._path([bar()._replace(high=10.,low=10.)]) == ("flat_entry",None)
    assert ca._path([bar(11.)._replace(open=11.)])[1][0] == 0.


def history():
    data={d:{"A":bar()} for d in DAYS}
    data[DAYS[4]]["A"]=bar(11.)
    data[DAYS[5]]["A"]=bar(11.,prev=11.,vol=90.)
    data[DAYS[6]]["A"]=bar(12.)
    return data


def study(data, days=DAYS):
    return ca.evaluate(days,{DAYS[5]:[(row(),["breakout","theme_pick"])]},
                       data,{DAYS[5]:"弱势"},Counter())


def test_prior_touch_is_frozen_partial_results_preserved():
    h=history()
    out=study(h)
    assert out["prior_ma5"] == {"缩量触线收回":1}
    assert out["strategy_hits"]["pullback"]==0
    assert out["strategy_hits"]["breakout"]==out["strategy_hits"]["theme_pick"]==1
    assert out["horizons"]["1"]["all"]["avg"]==20.
    assert out["horizons"]["5"]["market_strategy"]["市场/弱势"]["breakout"]["n"]==1
    assert out["horizons"]["5"]["groups"]["focus_top10"]["n"]==1
    assert out["horizons"]["5"]["groups"]["flow_follow"]["avg"] is None
    assert out["horizons"]["5"]["paired_points"]["breakout"]["avg"] is None
    h[DAYS[7]]={}
    broken=study(h)
    assert broken["prior_ma5"] == out["prior_ma5"]
    assert broken["horizons"]["1"]==out["horizons"]["1"]
    assert broken["horizons"]["3"]["coverage"]=={"gap":1}
    assert broken["horizons"]["5"]["coverage"]=={"gap":1}
    assert study(h,DAYS[:7])["horizons"]["3"]["coverage"]=={"pending":1}
    h[DAYS[5]]["A"]=bar(10.)
    assert study(h)["excluded"]=={"close_mismatch":1}


def test_daily_pairs_disjoint_equal_day_weight_and_offsets():
    items=[("1",8,0,0,{"focus"})]*8 + [("1",4,0,0,set()),("2",2,0,0,{"focus"}),
                                      ("2",4,0,0,set()),("3",100,0,0,{"focus"})]
    agg=ca._paired(items,"focus",["1","2","3"],2)
    assert (agg["avg"],agg["n"],agg["win_rate"])==(1.,2,50.)
    assert [a["avg"] for a in agg["non_overlapping"]]==[4.,-2.]


def test_never_default_regime_for_missing_limits(monkeypatch,tmp_path):
    def read(archive,name,day,cols,minimum=1):
        if name=="tushare_daily":
            return pd.DataFrame([dict(ts_code="A",**bar()._asdict())]).drop(columns="adj_factor")
        raise FileNotFoundError
    monkeypatch.setattr(ca,"fixed_table",read)
    monkeypatch.setattr(ca.Archive,"check",lambda self: None)
    counts=Counter()
    bars,label=ca._load_day(tmp_path,DAYS[0],NOW,{"A"},True,{},counts)
    assert label==ca.UNKNOWN and ca._path([bars["A"]])[0]=="gap"
    assert counts=={"factor":1,"regime":1}


def test_versions_rechecked_and_no_future_reads(tmp_path,monkeypatch):
    seen=[]
    monkeypatch.setattr(ca,"calendar",lambda *a,**kw:(DAYS,{}))
    monkeypatch.setattr(ca,"_pool_rows",lambda *a:([row()],1))
    monkeypatch.setattr(ca,"_stable_db",lambda *a:1)
    def frames(root,d,now,codes,flag,versions,errors):
        seen.append(d)
        return history()[d], "升温"
    monkeypatch.setattr(ca,"_load_day",frames)
    out=ca.run(tmp_path,6)
    assert seen==DAYS and out["horizons"]["5"]["all"]["n"]==1
    assert "ts_code" not in json.dumps(out,allow_nan=False)
    monkeypatch.setattr(ca,"_stable_db",lambda *a:2)
    with pytest.raises(ValueError,match="结果作废"):
        ca.run(tmp_path,6)


def test_binding_digest_does_not_fallback_to_legacy(tmp_path, monkeypatch):
    path = tmp_path/"closing_pool"/(DAYS[5]+".json")
    assert ca._cohort(tmp_path,DAYS[5],{},NOW) == "unbound"
    path.parent.mkdir()
    monkeypatch.setattr(ca, "read_pool", lambda *a, **kw: [row()])
    meta = dict(version=1, built="2026-02-09T19:30:06+08:00", day=DAYS[5],
                rows=1, pool=ca.digest([row()]))
    path.write_text(json.dumps(meta))
    assert ca._cohort(tmp_path,DAYS[5],{},NOW) == "bound"
    for change in (dict(pool="bad"),dict(day=DAYS[4]),dict(built="2026-02-09T14:59:01+08:00"),
                   dict(rows=0),dict(version=99),dict(built=None)):
        path.write_text(json.dumps({**meta,**change}))
        assert ca._cohort(tmp_path,DAYS[5],{},NOW) == "invalid"
    path.write_text("incomplete")
    assert ca._cohort(tmp_path,DAYS[5],{},NOW) == "invalid"


def test_no_mixed_periods(tmp_path, monkeypatch):
    monkeypatch.setattr(ca,"calendar",lambda *a,**kw:(DAYS,{}))
    rows = [row(),row(run_date=DAYS[6],created_at="2026-02-10 19:30:00",close=12)]
    monkeypatch.setattr(ca,"_pool_rows",lambda *a:(rows,1))
    monkeypatch.setattr(ca,"_stable_db",lambda *a:1)
    monkeypatch.setattr(ca,"_cohort",lambda cache,d,*a: "bound" if d==DAYS[6] else "unbound")
    monkeypatch.setattr(ca,"_load_day",lambda root,d,*a: (history()[d],ca.UNKNOWN))
    with pytest.raises(ValueError,match="两类"):
        ca.run(tmp_path,6)
    results = ca.run(tmp_path,6,cohort="bound")
    assert results["excluded"]=={"other_cohort":1}
    assert results["horizons"]["5"]["coverage"]=={"pending":1}
    assert ca.run(tmp_path,6,cohort="unbound")["horizons"]["5"]["coverage"]=={"ok":1}


def test_replacement_during_study_invalidates_result(tmp_path, monkeypatch):
    monkeypatch.setattr(ca,"calendar",lambda *a,**kw:(DAYS,{}))
    monkeypatch.setattr(ca,"_pool_rows",lambda *a:([row()],1))
    monkeypatch.setattr(ca,"_stable_db",lambda *a:1)
    path=tmp_path/"closing_pool"/(DAYS[5]+".json")
    path.parent.mkdir()
    def frames(root,d,*a):
        path.write_text("{}")
        return history()[d],ca.UNKNOWN
    monkeypatch.setattr(ca,"_load_day",frames)
    with pytest.raises(ValueError,match="批次发生变化"):
        ca.run(tmp_path,6)
