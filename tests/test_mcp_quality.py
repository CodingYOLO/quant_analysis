"""Quality regression. Only synthetic rows and temporary read-only SQLite snapshots."""
from datetime import timedelta
import numpy as np
import pandas as pd
import pytest

from mcp_server import v33_diagnosis as d, v34_window as window, v3_signal_contract as wire
from mcp_server import v3_research_contract as studies, v3_history
from scripts import check_mcp_l1_units as audit
from tests.test_mcp_signals import OPEN, CODES, quotes, live_case, DAY


def frames(v=100,c=100):
    def sample(i):
        now=OPEN+timedelta(seconds=i*30)
        q=quotes(now,i)[CODES[0]]
        q["vol"]*=100/v
        for field in ("inner","outer"):
            q[field]*=100/c
        return window.vector({CODES[0]:q},set(),now,CODES[:1])
    return np.stack([sample(i) for i in range(3)])


@pytest.mark.parametrize("v,c",[(1,1),(100,100),(1,100),(100,1)])
def test_independent_units_and_no_inventory_repricing(v,c):
    data=frames(v,c)
    assert window.unit_evidence(data[0])["units"][f"volume_x{v}_counter_x{c}"]==1
    ok,path=window.interval_flow(data,np.array([True]))
    assert ok[0] and path[0,0]==0
    assert path[-1,0]==pytest.approx(200008*0.2/1e8)
    data[2,0,3:7]=data[1,0,3:7]
    assert data[2,0,1]!=data[1,0,1]
    ok,path=window.interval_flow(data,np.array([True]))
    assert ok[0] and path[1,0]==path[-1,0]


@pytest.mark.parametrize("broken",["switch","stale","overcount","amount","price","reset","no_range"])
def test_inconsistent_units_hide_only_affected_sequence(broken):
    m=np.repeat(frames(),2,axis=1)
    last=m[-1,0]
    if broken=="switch":
        last[4:6]*=100
    elif broken=="stale":
        last[4:6]=m[-2,0,4:6]
    elif broken=="overcount":
        last[5]+=5
    elif broken=="amount":
        last[3]*=5
    elif broken=="price":
        last[3]+=20000
    elif broken=="reset":
        last[4]=1
    elif broken=="no_range":
        last[7:]=np.nan
    ok,path=window.interval_flow(m,np.array([True,True]))
    assert ok.tolist()==[False,True] and np.isnan(path[:,0]).all() and np.isfinite(path[:,1]).all()


def test_old_estimator_and_unbounded_flow_cannot_cross_receiver():
    args,body=live_case()
    data=body["result"]
    method=data.pop("flow_method")
    with pytest.raises(ValueError):
        wire.project(body,args,OPEN)
    data["flow_method"]=method
    data["rows"][0][4][-1][1]+=1
    with pytest.raises(ValueError):
        wire.project(body,args,OPEN)


def test_zero_origin_not_a_sign_change():
    f=wire.flow_state([0,60,120],[9,10,11],[0,1,2],window=True)
    assert f["state"]=="steady_in" and f["delta_yi"]==2
    g=wire.flow_state([0,60,120],[11,10,9],[0,-3,-2],window=True)
    assert g["state"]=="crossed_positive" and g["delta_yi"]==-2


def test_read_only_qa_stops_once_and_redacts():
    now=OPEN.replace(year=2026,month=12,day=30,hour=9,minute=40)
    row=dict(quotes(now,2)[CODES[0]],ts_code=audit.SYMBOL,pct_chg=1.21,private="HIDDEN")
    pairs=[]
    def fetch(path):
        pairs.append(path)
        if "/raw?" in path:
            return dict(ok=True,data={audit.SYMBOL:row})
        return dict(source="Web L1; merged fallback excluded",data_kind="REAL",live=True,
                   trade_date=now.date().isoformat(),
                   rows=[dict(available=True,quote=row.copy(),symbol=audit.SYMBOL)],
                   status=dict(data_kind="REAL",source="全推",trade_day_confirmed=True,
                               market_state="continuous_am",clock_phase="continuous_am",feed_running=True,
                               freshness="live",fullpush_updated_at_utc=now.isoformat()))
    for time,opened in ((now.replace(hour=12),True),(now,False),(now.replace(day=27),True),(now.replace(day=28),True),(now.replace(day=31),True)):
        assert "skipped" in audit.check(lambda:time,fetch,lambda *_:(opened,None))
    assert not pairs
    result=audit.check(lambda:now,fetch,lambda *_:(True,None))
    assert len(pairs)==2 and result["matched"]==1 and result["paired"]==1
    assert "HIDDEN" not in str(result) and audit.SYMBOL not in str(result)
    raw,batch=map(fetch,pairs.copy())
    batch["rows"][0]["quote"]["ts"]-=1
    assert audit.inspect_pair(raw,batch,now)==dict(skipped="unpaired_or_stale")
    batch["rows"][0]["available"]=False
    assert "skipped" in audit.inspect_pair(raw,batch,now)


@pytest.mark.parametrize("gap",[0,2,3,5,20])
def test_contiguous_net3_zero_and_negative_days(monkeypatch,gap):
    days=pd.bdate_range(end=DAY,periods=20).strftime("%Y%m%d").tolist()
    a=d.Archive(None,OPEN,days)
    net=[2,0,-1,3,-4]*4
    def partition(a,folder,day,keys,codes,**kw):
        index=days[::-1].index(day)
        if folder!="tushare_moneyflow" or index>=gap:
            return {}
        x=net[index]*10000
        return {"x":dict({k:0 for k in keys},trade_date=day,buy_lg_amount=max(x,0),sell_elg_amount=max(-x,0))}
    monkeypatch.setattr(d,"partition",partition)
    row=dict(m=dict(ret5=1,main_net_3d=99,main_net_amount=2),checks={})
    d.financial(a,{"x":row})
    assert row["m"]["main_net_3d"]==(1 if gap>=3 else None)
    assert row["m"]["main_net_amount"]==(2 if gap else None)
    assert row["orders"]==([gap,2,1,-1,-1] if gap>=5 else [gap,None,None,None,None])
    if gap>=5:
        assert row["m"]["positive5"]==2 and row["m"]["net5"]==0


def test_unrounded_above20():
    assert d.quality(dict(m=dict(close=10,ma20=9.999999,distance20=0),strong=False))[1]=="1"


def test_pullback_is_measured_against_prior_support_not_new_low():
    n=80
    close=np.linspace(9,10,n)
    bars=pd.DataFrame(dict(trade_date=pd.bdate_range(end=DAY,periods=n).strftime("%Y%m%d"),
                           open=close,low=close-.02,high=close+.03,close=close,vol=[100]*(n-1)+[40]))
    def check(low,close):
        bars.loc[n-1,["low","close","open"]]=[low,close,close]
        setup=d.setup_evidence(bars,dict(p05=8,p50=10,p95=12))
        rec=dict(code="a",review_if={},metrics=dict(close=close,net5=None,prior5=None,net20=None,
                          main_net_amount=None,main_net_3d=None,positive5=None))
        wire.enrich(rec,["a",[0,None,None,None,None],setup],DAY)
        return rec
    held=check(9.91,10)
    loss=check(8.8,9.0)
    recovered=check(8.8,10)
    basis=[r["pullback"]["prior_low"] for r in (held,loss,recovered)]
    assert len(set(basis))==1
    assert held["pullback"]["state"]=="shrink_reclaim_watch"
    assert loss["pullback"]["state"]=="support_lost"
    assert recovered["pullback"]["state"]=="undercut_recovered"
    assert "成本P50" in str(held) and "主力平均成本" not in str(held)
    bars.loc[n-1,"vol"]=0
    assert check(9.91,10)["pullback"] is None


def test_etf_no_default_expansion_and_stale_gaps(tmp_path):
    base=dict(kind="etf",code="510300.SH")
    name="research_price_history"
    old=studies.normalize(name,base)
    assert "with_basket" not in studies.normalize(name,dict(base,with_basket=False))
    new=studies.normalize(name,dict(base,with_basket=True))
    assert studies.required(new)-studies.required(old)==studies.BASKET
    assert studies.decode(studies.encode(new))==new
    for args in (dict(kind="stock",code="600001.SH",with_basket=True),dict(base,with_basket=1),
                 dict(base,with_basket=True,period="D",cursor="a"*24+".1")):
        with pytest.raises(ValueError):
            studies.normalize(name,args)
    days=pd.bdate_range(end=DAY,periods=21).strftime("%Y%m%d").tolist()
    assert v3_history.basket_window(d.Archive(tmp_path,OPEN,days))==[]
    assert not list(tmp_path.iterdir())
    history=[dict(label_day=t,expected_as_of=s,delta_yi=1,gap=None,ingested_at=OPEN.isoformat())
             for s,t in zip(days,days[1:])]
    assert studies.basket_projection(history,DAY,OPEN)["windows"]["20"]["delta_yi"]==20
    history[-2].update(delta_yi=None,gap="stale")
    del history[-2]["ingested_at"]
    out=studies.basket_projection(history,DAY,OPEN)
    assert out["coverage"]==.95 and out["windows"]["5"]["delta_yi"] is None
    assert out["windows"]["1"]["delta_yi"]==1
    history[-2]["delta_yi"]=0
    with pytest.raises(ValueError):
        studies.basket_projection(history,DAY,OPEN)


def test_reviewed_pack_and_independent_probe(tmp_path,monkeypatch):
    from scripts import prepare_mcp_quality as package
    files=package.assemble()
    assert len(files)==5 and all(k.startswith("mcp_server/") for k in files)
    assert set(files).isdisjoint({package.signals.HUB,package.signals.HANDLER})
    assert all(package.LIVE[key]!=package.TARGET[key] for key in files)
    compile(package.probe_source(),"<test>","exec")
    monkeypatch.setattr(package.signals,"source",lambda _:b"pass")
    with pytest.raises(ValueError):
        package.assemble()
    with pytest.raises(ValueError):
        package.probe_source()


def test_first_session_lag_keeps_conflict_visible_but_excludes_value(tmp_path):
    import sqlite3
    db=tmp_path/"macro.db"
    con=sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE metric_meta(code TEXT,freq TEXT,unit TEXT,lag_days INTEGER,enabled INTEGER);
    INSERT INTO metric_meta VALUES ('etf_share_chg','daily','亿份',1,1);
    CREATE TABLE macro_daily(code TEXT,trade_date TEXT,as_of TEXT,source TEXT,is_stale INTEGER,value REAL,ingested_at TEXT);
    INSERT INTO macro_daily VALUES ('etf_share_chg','20261221','20261218','tushare:fund_share',1,1,'2026-12-21 09:35:00');
    """)
    con.close()
    out=v3_history._basket(db,["20261218","20261221"],OPEN,explain_gaps=True)
    assert out["history"][0]["gap"]=="calendar_lag_conflict"
    assert out["history"][0]["delta_yi"] is None and out["sum_yi"] is None
