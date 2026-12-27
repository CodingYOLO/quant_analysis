"""V3.3 factor tests use the original validated screener fixtures. No network."""
from datetime import datetime
import os

import pandas as pd
import pytest

from mcp_server import v33_diagnosis as diag, v3_signal_contract as wire
from tests.test_mcp_research_delivery import STAMP, daily_files
from tests.test_mcp_v2 import make_scan

DAY = "20261221"


@pytest.fixture
def selection(daily_files):
    cache,paths=daily_files
    path,data=make_scan(cache,paths)
    data["name"]=["测试"+str(i) for i in range(len(data))]
    data["pat_platform_breakout"]=pd.Series(True,index=data.index,dtype="boolean")
    data.loc[1,"pat_platform_breakout"]=False
    data.loc[2,"pat_platform_breakout"]=None
    data.loc[3,"rps120"]=None
    data["unreleased"]="PRIVATE"
    data.to_parquet(path)
    os.utime(path,(STAMP.timestamp()-20,)*2)
    return cache,path


def diagnose(cache,n=10,**kw):
    symbols = kw.pop("symbols",[f"600{i:03d}" for i in range(n)])
    args=wire.normalize("research_candidates",dict(symbols=symbols,**kw))
    result,_=diag.read(cache,STAMP,DAY,args)
    assert "PRIVATE" not in str(result)
    return wire.projection(result,args,DAY)


@pytest.mark.parametrize("n",[1,42,100])
def test_pages_and_gaps(selection,n):
    cache,path=selection
    data=diagnose(cache,n,strategy="platform",sort_by="rps120",limit=20)
    assert data["unique"]==n and data["unknown"]==int(n>2)
    assert data["rejected"]==int(n>1)
    assert data["matched"]==max(1,n-2)
    first=data["candidates"][0]
    assert first["metrics"]["net5"] is None and first["structure"]["bars"]==0
    assert "mainrise" in first["signals"]["missing"]
    if n>20:
        cursor=data["next_cursor"]
        second=diagnose(cache,n,strategy="platform",sort_by="rps120",limit=20,cursor=cursor)
        assert second["candidates"][0]["rank"]==21
        assert {r["code"] for r in second["candidates"]}.isdisjoint(r["code"] for r in data["candidates"])
        with pytest.raises(ValueError):
            diagnose(cache,n,limit=20,cursor=cursor)
        os.utime(path,(STAMP.timestamp()-10,)*2)
        with pytest.raises(ValueError):
            diagnose(cache,n,strategy="platform",sort_by="rps120",limit=20,cursor=cursor)


def test_ambiguous_and_unknown(selection):
    data=diagnose(selection[0],symbols=["600001","SH600001","测试2","未上市"])
    assert data["duplicate_positions"]==[2] and data["unresolved"]==[dict(position=4,reason="absent")]
    assert data["matched"]==2 and data["unknown"]==0
    assert diagnose(selection[0],symbols=["未上市"])["matched"]==0


def test_partial_orders_and_conflict(monkeypatch):
    dates=pd.bdate_range(end=DAY,periods=20).strftime("%Y%m%d").tolist()
    a=diag.Archive(None,STAMP,dates)
    def partition(a,folder,day,keys,codes,minimum=4000,optional=()):
        if folder!="tushare_moneyflow":
            return {}
        def order(net):
            return dict({k:0 for k in keys},trade_date=day,buy_lg_amount=net*10000)
        return {k:order(1) for k in codes if k!="missing" or day not in dates[:-5]}
    monkeypatch.setattr(diag,"partition",partition)
    rows={k:dict(m=dict(ret5=-3,main_net_amount=2 if k=="conflict" else 1),checks={})
          for k in ("missing","complete","conflict")}
    diag.financial(a,rows)
    assert rows["complete"]["m"]["net20"]==20
    assert rows["complete"]["checks"]["bull_div"]
    assert rows["missing"]["m"]["net5"]==5 and "net20" not in rows["missing"]["m"]
    assert "net5" not in rows["conflict"]["m"]



from datetime import timedelta
from mcp_server import v34_window as live

OPEN = datetime.fromisoformat("2026-12-21T10:08:00+08:00")
CODES = ["600001.SH","600002.SH","600003.SH","600004.SH","600005.SH","600006.SH"]


def quotes(stamp, i):
    return {c:dict(ts_code=c,ts=stamp.timestamp()-2,price=10+(i if i!=3 else -1)*0.01,
                   # Physically paired lots: cumulative volume = inner + outer.
                   low=9.8,high=10.9,amount=1e8+i*100000+i*i*2,prev_close=9.9,
                   vol=100000+i*100,inner=49000+i*40,outer=51000+i*60,turnover_rate=1.1,vol_ratio=1.6,bid_px=[10,9,8,7,6],
                   ask_px=[11,12,13,14,15],bid_vol=[9]*5,ask_vol=[3]*5) for c in CODES}


def live_case(minutes=5, corrupt=False):
    live.clear()
    args=wire.normalize("research_intraday",dict(symbols=CODES,minutes=minutes))
    for i in range(minutes*2):
        when = OPEN-timedelta(seconds=(minutes*2-i)*30)
        rows = quotes(when,i)
        rows[CODES[1]]["outer"]=0
        if i==3:
            rows[CODES[2]]["amount"]=1
        live.record(rows,set(),when,lambda c:True)
    rows = quotes(OPEN,minutes*2)
    if corrupt:
        rows[CODES[0]]["vol_ratio"]=float("nan")
        rows[CODES[0]]["bid_px"][3]=1000
        rows[CODES[1]]["ts"]-=200
    df = pd.DataFrame([dict(close=9.9,ma20=10.0,high20=10.02,industry="行业",rsi_g13=3,
                      rsi_l13=12,limit_ups_60d=3,act_rank=100,first_surge_setup=True)]*len(CODES),index=CODES)
    data = live.research(rows,{CODES[3]},OPEN,args,df,"2026-12-18T18:05:03+08:00",lambda c:True)
    body = dict(kind="signals",source=wire.SOURCE,data_kind="REAL",required=sorted(wire.LIVE),
                today_open=True,live=True,actual_day="20261218",required_day="20261218",
                query_time=OPEN.isoformat(),generated_at=OPEN.isoformat(),trade_date="2026-12-18",result=data)
    return args,body


@pytest.mark.parametrize("minutes",[5,15,30])
def test_l1_window(minutes):
    args,body=live_case(minutes)
    result=wire.project(body,args,OPEN)
    assert result["paired"]==4 and result["current"]==5
    assert result["industries"][0]["paired"]==3
    assert result["industries"][0]["up_pct"]==[100.0]*len(result["times"])
    assert result["industries"][0]["trajectory"]["retained_pct"]==100
    a,b,c,d=result["stocks"][:4]
    assert a["book"]["pending_imbalance"]==0.5 and len(a["path"])==minutes*2+1
    assert a["crossing_count"]>=2
    assert a["flow"]["state"]=="inflow_growing" and "volume_breakout" in a["checks"]["passed"]
    assert b["flow"] is None and b["window_available"]
    assert c["available"] and not c["window_available"] and not d["available"]
    assert result["factor_day"]=="20261218" and result["trade_date"]=="2026-12-21"
    assert result["span_seconds"]==60*minutes
    assert len(a["sampled_minutes"])==minutes and "reclaim20" not in a["checks"]["passed"]
    assert all(sum(row)==4 for row in result["charts"]["market_heat_counts"])


def test_live_failures():
    args,body=live_case(corrupt=True)
    result=wire.project(body,args,OPEN)
    assert result["stocks"][0]["book"] is None
    assert result["stocks"][0]["reference"]["volume_ratio"] is None
    assert not result["stocks"][1]["available"]
    with pytest.raises(ValueError):
        wire.project(body,args,OPEN+timedelta(seconds=31))
    body["result"]["ts"][2]+=90
    with pytest.raises(ValueError):
        wire.project(body,args,OPEN)
    for t in (OPEN.replace(hour=12),OPEN.replace(hour=15),OPEN.replace(day=26)):
        with pytest.raises(ValueError):
            wire.session_start(t)


def test_disconnect_recovery_and_lunch(monkeypatch):
    args,_=live_case()
    assert live.recent(OPEN,5)
    assert not live.recent(OPEN,15)
    assert not live.recent(OPEN.replace(hour=13),5)
    now=OPEN+timedelta(seconds=90)
    live.record(quotes(now,11),set(),now,lambda _:True)
    assert len(live._RING)==1
    d=live.research(quotes(now,12),set(),now,args,pd.DataFrame(),None,lambda _:True)
    assert not d["rows"][0][4] and len(d["market"])==1
    monkeypatch.setattr(live,"_permission",lambda:wire.CLOSED)
    live.capture()
    assert not live._RING


def test_no_false_reversal():
    x=wire.flow_state([0,30,60],[1,2,3],[-3,-2,-1])
    assert x["state"]=="outflow_narrowed" and x["pace_change_yi_min"]==0
    assert wire.flow_state([0,30,60],[1,2,3],[2,1,-1])["price_up_net_down"]
    assert wire.flow_state([0,30,60],[3,2,1],[-3,-2,1])["state"]=="crossed_positive"



def test_approved_overlay_auth_and_regression(selection,monkeypatch):
    from fastapi import FastAPI, APIRouter
    from fastapi.testclient import TestClient
    from types import ModuleType
    from scripts import prepare_mcp_signals as package
    files=package.assemble()
    assert len(files)==5
    web=ModuleType("signals_overlay")
    web.__file__=str(package.ROOT/package.HANDLER)
    exec(compile(files[package.HANDLER],web.__file__,"exec"),web.__dict__)
    monkeypatch.setattr(web,"_now",lambda:STAMP)
    monkeypatch.setattr(live,"_permission",None)
    additional=set()
    monkeypatch.setattr(web.batch_policy,"read_scopes",
        lambda max_scopes,path:additional if path.name=="mcp-signals.json" else set())
    async def read(fn,*args):
        return fn(*args)
    app=FastAPI()
    router=APIRouter(prefix="/api/mcp")
    web.install(router,read,lambda:wire.CLOSED-wire.SCOPES,lambda:selection[0])
    app.include_router(router)
    client=TestClient(app)
    args=wire.normalize("research_candidates",dict(symbols=["600001"]))
    h={wire.HEADER:wire.encode(args)}
    assert client.get(wire.PATH,headers=h).status_code==403
    additional.add("v33_diagnose")
    assert client.get(wire.PATH+"?url=x",headers=h).status_code==422
    assert client.get(wire.PATH,headers=list(h.items())*2).status_code==422
    got=client.get(wire.PATH,headers=h)
    assert got.status_code==200 and got.headers["cache-control"]=="private, no-store"
    assert wire.project(got.json(),args,STAMP)["matched"]==1
    assert client.get(wire.PATH,headers=h).status_code==429
    assert client.get("/api/mcp/v2/signals").status_code==404
    assert client.get("/api/mcp/v3/research").status_code==422
    assert (package.ROOT/package.HUB).read_bytes()!=files[package.HUB]



def test_real_hook_is_optional_and_sampler_failure_isolated(monkeypatch):
    from types import ModuleType
    from scripts import prepare_mcp_signals as package
    from app.strategy import realtime_fund
    instance=ModuleType("sample_overlay")
    exec(compile(package.assemble()[package.HUB],package.HUB,"exec"),instance.__dict__)
    monkeypatch.setattr(instance,"stock_df",lambda:pd.DataFrame({"pct_chg":[1,-1,0]}))
    monkeypatch.setattr(instance,"_industry_map",dict)
    monkeypatch.setattr(realtime_fund,"sector_board",lambda *_:[])
    def broken():
        raise RuntimeError("unavailable")
    monkeypatch.setattr(live,"capture",broken)
    instance.record_market_history()
    assert instance._BREADTH_HISTORY[-1][1]["up"]==1 and len(instance._SECTOR_HISTORY)==1


def test_same_tick_revision_excluded_and_bad_book_does_not_poison_market():
    args,body=live_case()
    q=quotes(OPEN,10)
    q[CODES[0]]["ts"]-=30
    q[CODES[-1]]["bid_vol"]=[]
    r=live.research(q,set(),OPEN,args,pd.DataFrame(),None,lambda _:True)
    assert not r["rows"][0][4] and r["rows"][-1][1] is None
    assert r["paired"]==4 and r["valid"]==6
    assert not r["sectors"]
    body["result"]=r
    result=wire.project(body,args,OPEN)
    assert result["factor_day"] is None
    r["distribution"][0][0]+=1
    with pytest.raises(ValueError):
        wire.project(body,args,OPEN)


def test_approved_ambient_sources_only(monkeypatch):
    from types import SimpleNamespace
    import app.config as config
    import app.strategy.realtime_hub as hub
    monkeypatch.setattr(config,"get_settings",lambda:SimpleNamespace(fullpush_demo=True))
    with pytest.raises(ValueError):
        live.live_rows(hub)
    monkeypatch.setattr(config,"get_settings",lambda:SimpleNamespace(fullpush_demo=False))
    monkeypatch.setattr(hub,"_CLIENT",SimpleNamespace(running=True))
    monkeypatch.setattr(hub,"snapshot",lambda:SimpleNamespace(
        read_l1=lambda:({},set()),read_status=lambda:{"source":"fallback"}))
    with pytest.raises(ValueError):
        live.live_rows(hub)



def test_page_rejects_adjustment_replacement(selection):
    cache,_=selection
    p=cache/"tushare_adj_factor"/(DAY+".parquet")
    p.parent.mkdir(exist_ok=True)
    pd.DataFrame({"ts_code":["600000.SH"],"adj_factor":[1.],"trade_date":[DAY]}).to_parquet(p)
    os.utime(p,(STAMP.timestamp()-20,)*2)
    cur=diagnose(cache,42)["next_cursor"]
    os.utime(p,(STAMP.timestamp()-10,)*2)
    with pytest.raises(ValueError):
        diagnose(cache,42,cursor=cur)


def test_deployed_web_without_mac_transport(selection,monkeypatch):
    import sys
    from types import ModuleType
    from scripts import prepare_mcp_signals as package
    monkeypatch.setitem(sys.modules, "mcp_server.batch_output", None)
    files=package.assemble()
    web=ModuleType("web_only")
    exec(compile(files[package.NEW[1]],package.NEW[1],"exec"),web.__dict__)
    args=wire.normalize("research_candidates",{"symbols":["600001.SH"]})
    data,_=web.read(selection[0],STAMP,DAY,args)
    assert wire.projection(data,args,DAY)["matched"]==1
    live=wire.normalize("research_intraday",{"symbols":["600001.SH","920001.BJ"]})
    assert wire.decode(wire.encode(live))==live
    for bad in ("000001.SH","302001.SZ","510300.SH","600000.SZ","600001.sh","600001.SH "):
        with pytest.raises(ValueError):
            wire.normalize("research_intraday",{"symbols":[bad]})
