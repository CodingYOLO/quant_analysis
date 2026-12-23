"""Isolated V3 research input checks. Never subscribe to data."""
from datetime import timedelta
import os

import pandas as pd
import pytest

from app.data.fullpush.snapshot import MarketSnapshot
from mcp_server import minute_study, v3_etf, v3_flow, v3_series
from tests.test_mcp_research_inputs import bars, CODE, NOW


def test_adjust_before_aggregation_and_no_inference_across_missing_factor():
    days=["20261222","20261223"]
    df=bars(days,NOW)
    df["close"]=df.close.astype(float)
    df.iloc[10,df.columns.get_loc("close")]=10.5
    factors=pd.DataFrame(dict(ts_code=CODE,trade_date=days,adj_factor=[1,2]))
    factors.attrs.update(data_kind="MOCK",source="tushare_adj_factor")
    def read():
        return minute_study.study_minutes(df,CODE,days,through=NOW,now=NOW,limit=120,
                                          adjustment="qfq",factors=factors)
    result=read()
    assert result["anchor"]=="20261223"
    rows=result["periods"][60]["history"]
    assert [r["close"] for r in rows]==[5.5]*4+[11]*2
    assert rows[0]["vol"]==6000 and rows[0]["amount"]==63000
    assert result["periods"][5]["history"][0]["low"]==4.5
    assert df.close.iloc[10]==10.5
    factors.loc[0,"adj_factor"]=0
    with pytest.raises(ValueError):
        read()
    factors.loc[0,"adj_factor"]=1
    factors.loc[1,"trade_date"]="20261224"
    with pytest.raises(ValueError):
        read()


def test_atomic_sample_excludes_fallback_stale_lost_and_switched_names():
    snapshot=MarketSnapshot()
    members={f"60000{i}.SH":"甲" if i<3 else "乙" for i in range(10)}
    samples=[]
    for i in range(4):
        at=NOW-timedelta(seconds=30*(3-i))
        for j,(code,group) in enumerate(members.items()):
            q=dict(ts_code=code,price=10-i*.1 if group=="甲" else 10+i*.1,prev_close=10,
                   inner=100000+i*10000*(group=="乙"),outer=100000+i*10000*(group=="甲"),
                   ts=at.timestamp()-(100 if j==9 else 1))
            if j==8 and i==2:
                q["inner"]=10
            snapshot.update(q)
        if i==1:
            snapshot.update_external([dict(ts_code="600007.SH",price=12)])
        mapping=members if i!=2 else {**members,"600006.SH":"改名"}
        samples.append(v3_flow.sample_l1(snapshot,mapping,at,trade_day=True,data_kind="MOCK"))
    result=v3_flow.rotation_window(samples,NOW,trade_day=True)
    assert result["paired"]==6 and result["eligible_union"]==9
    best=result["most_improved"][0]
    assert best["industry"]=="甲" and best["opposite_price_flow"] and best["up_in_window"]==0
    assert best["last_rate_change"]<0 and best["rates_yi_per_minute"][0]>0
    assert result["most_reduced"][0]["up_in_window"]==3
    with pytest.raises(ValueError):
        v3_flow.rotation_window(samples,NOW+timedelta(minutes=2),trade_day=True)
    with pytest.raises(ValueError):
        v3_flow.rotation_window(samples[::-1],NOW,trade_day=True)


def test_benchmark_requires_same_dates_and_never_becomes_fund_return(tmp_path,monkeypatch):
    dates=pd.bdate_range(end=NOW.date()-timedelta(days=1),periods=85).strftime("%Y%m%d").tolist()
    monkeypatch.setattr(v3_etf,"calendar",lambda *a:(dates,{}))
    monkeypatch.setattr(v3_series,"_next_open",lambda *a:"20261223")
    folder=tmp_path/"tushare_index_range"
    folder.mkdir()
    def put(code,drop=False):
        frame=pd.DataFrame(dict(ts_code=code,trade_date=dates,vol=1000,high=200,low=90,open=100,
                                close=range(100,185),pre_close=range(99,184)))
        path=folder/f"{code}_{dates[0]}_{dates[-1]}.parquet"
        (frame.drop(7) if drop else frame).to_parquet(path)
        os.utime(path,(NOW.timestamp()-5,)*2)
    for code in v3_etf.BOARD_REFERENCE.values():
        put(code)
    def check():
        return v3_etf.compare_references(tmp_path,list(v3_etf.BOARD_REFERENCE),NOW)
    result=check()
    assert len(result["order_20d"])==3 and "price" in result["missing_fund_fields"]
    x=result["references"]["510300.SH"]
    assert x["symbol"]=="000300.SH" and x["price_unit"]=="点"
    assert x["alignment"]["missing"]==["W","M"] and not x["alignment"]["all_above"]
    assert x["periods"]["D"]["count"]==85 and x["levels"]
    put("000300.SH",True)
    assert check()["missing_indices"]==["000300.SH"]
    with pytest.raises(ValueError):
        v3_etf.index_series(tmp_path,"510300.SH",NOW)


def test_analogue_training_observation_and_target_are_disjoint():
    from mcp_server.v3_compare import analogues
    dates=pd.bdate_range(end=NOW.date(),periods=120).strftime("%Y%m%d").tolist()
    bars=[dict(end=d,close=100+i%15) for i,d in enumerate(dates)]
    study=dict(symbol=CODE,trade_date=dates[-1],source="synthetic",live=False,
               adjustment="qfq",data_kind="MOCK",periods={"D":{"history":bars}})
    r=analogues(study)
    chosen=sorted(r["outcomes"],key=lambda item:item["start"])
    assert len(chosen)>=2
    assert all(a["outcome_end"]<b["start"] for a,b in zip(chosen,chosen[1:]))
    assert chosen[-1]["outcome_end"]<r["target_start"]
    for row in chosen:
        close=bars[dates.index(row["matched_through"])]["close"]
        last=bars[dates.index(row["outcome_end"])]["close"]
        assert row["forward_pct"]==round(100*(last/close-1),4)
    with pytest.raises(ValueError):
        analogues(dict(study,adjustment="none"))


def test_comparison_does_not_merge_mismatched_prices_or_costs():
    from mcp_server.v3_compare import compare
    dates=pd.bdate_range(end=NOW.date(),periods=21).strftime("%Y%m%d").tolist()
    day=dates[-1]
    rows=[dict(code=CODE,rank=1,industry="甲",metrics=dict(close=120))]
    bars=[dict(end=d,close=100+i) for i,d in enumerate(dates)]
    base=dict(trade_date=day,symbol=CODE,data_kind="REAL_LOCAL_CACHE",live=False)
    tech=dict(base,adjustment="qfq",anchor=day,levels=None,alignment={},
              periods={"D":dict(history=bars,movement=dict(available=False))})
    flow=dict(base,days=dates[-20:],net_yi=[-2]*15+[-1]*5,unit="亿元")
    inputs={CODE:dict(technical=tech,flow=flow)}
    r=compare(day,rows,inputs)["rows"][0]
    assert r["missing"]==["chips"] and r["divergence_rule_hit"]
    assert r["improved_still_negative"] and not r["negative_to_positive"]
    inputs[CODE]["chip"]=dict(available=True,date=day,symbol="600002.SH")
    with pytest.raises(ValueError):
        compare(day,rows,inputs)
    inputs[CODE].pop("chip")
    bars[-1]["close"]+=1
    with pytest.raises(ValueError):
        compare(day,rows,inputs)
