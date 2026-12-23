"""Synthetic complete partitions and mounted release. No production I/O."""
from datetime import timedelta
import json
import os
from types import ModuleType

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import pandas as pd
import pytest

from mcp_server import v2_request as req, v2_contract as out, v2_readonly as web, v2_screen as screen
from scripts import prepare_mcp_v2 as release
from tests.test_mcp_research_delivery import daily_files, STAMP, partition
from tests.test_mcp_stock_study import write, CODE


def project(body, kind, args):
    # Simulate the site's wire format only for the receiver's validation tests.
    assert body["data_kind"]=="MOCK"
    with pytest.raises(ValueError):
        out.project(body,kind,args,STAMP)
    return out.project(dict(body,data_kind="REAL"),kind,args,STAMP)


def test_full_screener_equivalence():
    site=screen.site
    presets=screen.presets()
    assert (len(site._FACTOR_INDEX),len(site._CUSTOM_COLS),len(presets))==(187,78,31)
    fields={f["col"] for f in site._FACTOR_INDEX.values()}|site._CUSTOM_COLS|{s for _,s in presets.values()}
    flags={f["col"] for f in site._FACTOR_INDEX.values() if f["op"] in ("true","false")}
    frame=pd.DataFrame({c:[True,False]*4 if c in flags else [0,1,2,3,5,17,73,100] for c in fields})
    frame["ts_code"]=[f"60000{i}.SH" for i in range(8)]
    frame["industry"]="MOCK"
    for key,f in site._FACTOR_INDEX.items():
        assert screen.filter_frame(frame,keys=[key],custom=[])["matched"]==site._apply_condition(frame,f).sum(),key
    for col in site._CUSTOM_COLS:
        custom=[dict(col=col,op="ge",val=2)]
        assert screen.filter_frame(frame,keys=[],custom=custom)["matched"]==site._apply_customs(frame,custom).sum()
    for name,(keys,order) in presets.items():
        r=screen.filter_frame(frame,keys=[],custom=[],preset=name)
        mask=pd.Series(True,index=frame.index)
        for k in keys:
            mask &= site._apply_condition(frame,site._FACTOR_INDEX[k])
        assert r["matched"]==mask.sum() and r["order"]==order and r["keys"]==list(keys)
        assert r["candidates"]==frame[mask].sort_values([order,"ts_code"],ascending=[False,True]).ts_code[:5].tolist()


def test_do_not_treat_missing_false_as_valid_or_fallback_to_market():
    key,rule=next((k,f) for k,f in screen.site._FACTOR_INDEX.items() if f["op"]=="false")
    frame=pd.DataFrame(dict(ts_code=["600001.SH","600002.SH","600003.SH"],
                            rps120=[91,92,93],industry=["甲","甲","乙"]))
    frame[rule["col"]]=[None,False,False]
    assert screen.filter_frame(frame,industry="甲",keys=[key],custom=[])["candidates"]==["600002.SH"]
    for bad in [dict(industry="未知"),dict(keys=["bad"]),dict(preset="accum"),
                dict(custom=[dict(col="secret",op="ge",val=5)])]:
        with pytest.raises(ValueError):
            screen.filter_frame(frame,**dict({"keys":[key],"custom":[]},**bad))


def make_scan(cache,paths):
    codes=[f"600{i:03d}.SH" for i in range(1000)]+[f"00{i:04d}.SZ" for i in range(3000)]
    df=pd.DataFrame(dict(ts_code=codes,industry=["甲","乙"]*2000,name="PRIVATE",rps120=80,
                         ma20=5,ma60=4,close=6,ret5=.1,pe_ttm=[10,20,30,40]*1000))
    path=cache/"factor_table"/"20261221_v45.parquet"
    path.parent.mkdir()
    df.to_parquet(path)
    df[["ts_code","close"]].assign(trade_date=paths[-1].stem).to_parquet(paths[-1])
    for file in path,paths[-1]:
        os.utime(file,(STAMP.timestamp()-20,)*2)
    return path,df


SCAN=dict(keys=["rps120_ge70"],filters=["pe_ttm:lt:25"],industry="甲",preset="")


def test_read_scan(daily_files):
    cache,paths=daily_files
    path,df=make_scan(cache,paths)
    body=web.research(cache,"scan",SCAN,now=STAMP,mock=True)
    result=project(body,"scan",SCAN)
    assert result["funnel"]==[2000,1000] and result["matched_pct"]==50
    assert result["candidates"]==sorted(df[df.industry.eq("甲") & df.pe_ttm.lt(25)].ts_code)[:5]
    assert "PRIVATE" not in str(body)
    body["result"]["funnel"][1]+=1
    with pytest.raises(ValueError):
        project(body,"scan",SCAN)
    df["close"]=8
    df.to_parquet(path)
    os.utime(path,(STAMP.timestamp()-20,)*2)
    with pytest.raises(ValueError):
        web.research(cache,"scan",SCAN,now=STAMP,mock=True)


def test_combined_study(daily_files):
    cache,paths=daily_files
    day=paths[-1].stem
    args=dict(code=CODE,parts=["periods","chips","flows"])
    write(cache,"tushare_cyq_perf_all",day,dict(cost_15pct=35,cost_50pct=44,cost_85pct=57,weight_avg=45,winner_rate=0))
    body=web.research(cache,"study",args,now=STAMP,mock=True)
    parts=project(body,"study",args)["parts"]
    assert parts["periods"]["comparison"]=="insufficient" and not parts["flows"]["available"]
    assert parts["chips"]["winner"]==0 and parts["periods"]["periods"]["D"]["indicators"]["ma"]["ma20"]==57.5
    body["result"]["modified_at"]["chips"]=(STAMP-timedelta(days=1)).isoformat()
    limited=project(body,"study",args)["parts"]
    assert limited["periods"]["available"] and not limited["chips"]["available"]
    row={f"{side}_{size}_{measure}":100 for side in ("buy","sell")
         for size in ("lg","elg") for measure in ("amount","vol")}
    for i,p in enumerate(paths[-20:]):
        write(cache,"tushare_moneyflow",p.stem,dict(row,buy_lg_amount=10100 if i>=15 else 100))
    args["parts"]=["flows"]
    result=project(web.research(cache,"study",args,now=STAMP,mock=True),"study",args)
    assert set(result["parts"])=={"flows"} and result["parts"]["flows"]["recent_minus_prior_five_yi"]==5


def test_volume_unit_and_bad_day(daily_files):
    cache,paths=daily_files
    codes=([f"600{i:03d}.SH" for i in range(1000)]+[f"00{i:04d}.SZ" for i in range(3000)]+["920001.BJ"])
    for n,p in enumerate(paths[-6:],1):
        pd.DataFrame(dict(ts_code=codes,trade_date=p.stem,amount=n*100)).to_parquet(p)
        os.utime(p,(STAMP.timestamp()-5,)*2)
    body=web.research(cache,"volume",{},now=STAMP,mock=True)
    result=project(body,"volume",{})
    assert result["amount_yi"]==24 and result["ratio_to_prior5"]==2 and result["included"]==4000
    with pytest.raises(ValueError):
        out.project(dict(body,data_kind="REAL"),"volume",{},STAMP+timedelta(seconds=31))
    os.utime(paths[-2],(STAMP.timestamp()+1,)*2)
    with pytest.raises(ValueError):
        web.research(cache,"volume",{},now=STAMP,mock=True)


def assembled(name):
    module=ModuleType("candidate")
    exec(compile(release.assemble()[name],name,"exec"),module.__dict__)
    return module


def test_tail_counterexample_outside_top_five(partition,monkeypatch):
    cache,base,tail,df=partition
    version=assembled(release.CLOSED)
    monkeypatch.setattr(web,"closed_research",version)
    data=json.loads(base.read_text())
    for i in range(10):
        start,end=([(1,4)]*5+[(-2,-1),(-1,1),(-1,0),(1,1),(2,1)])[i]
        ix=df.index[i*100:i*100+100]
        for code in df.loc[ix,"ts_code"]:
            data["data"][code][1]=start
        df.loc[ix,"industry"]=f"MOCK{i}"
        df.loc[ix,"net_day_yi"]=end
        df.loc[ix,"tail_net_yi"]=end-start
    base.write_text(json.dumps(data))
    os.utime(base,(STAMP.replace(hour=14,minute=30).timestamp(),)*2)
    df.to_parquet(tail)
    os.utime(tail,(STAMP.timestamp()-3,)*2)
    old=version.read_research(cache,{"close_industry","close_flow"},now=STAMP)
    assert all(r["end_yi"]>0 for r in old["rotation"]["increases"]) and "counts" not in old["rotation"]
    body=web.research(cache,"tail",{},now=STAMP,mock=True)
    r=project(body,"tail",{})
    assert r["groups"]==10 and r["counterexample"]["industry"]=="MOCK5"
    assert r["counts"]==dict(improved=8,unchanged=1,deteriorated=1,positive_from_positive=5,
                             positive_from_zero=0,positive_from_negative=1,ended_zero=1,still_negative=1)
    body["result"]["counterexample"]["end_yi"]=1
    with pytest.raises(ValueError):
        project(body,"tail",{})


def test_route_is_gated_and_limited(monkeypatch,daily_files):
    cache,paths=daily_files
    make_scan(cache,paths)
    from hashlib import sha256
    import mcp_server.v1 as v1
    # Local defaults intentionally have no grants. Reproduce the deployed baseline in memory.
    name="mcp_server/v1.py"
    live=(release.ROOT/name).read_bytes().replace(b"frozenset()",b'frozenset({"market"})',1)
    assert sha256(live).hexdigest()==release.BASELINE[name]
    monkeypatch.setattr(v1,"ENABLED",frozenset({"market"}))
    module=assembled(release.ROUTER)
    private=cache/"policy"
    private.mkdir(mode=0o700)
    path=private/"scopes.json"
    monkeypatch.setattr(web,"POLICY",path)
    monkeypatch.setattr(web,"_now",lambda:STAMP)
    monkeypatch.setattr(module,"_cache_dir",lambda:cache)
    monkeypatch.setattr(web.batch_policy,"current",lambda maximum: {"screen_count","screen_candidates"})
    def auth(request: Request):
        if request.headers.get("x-test")!="mock":
            raise HTTPException(401)
        return "MOCK"
    app=FastAPI()
    app.include_router(module.make_router(auth))
    _,url=req.request("scan",SCAN)
    with TestClient(app) as c:
        assert c.get(url).status_code==401
        c.headers["x-test"]="mock"
        assert c.get(url).status_code==403
        path.write_text('["v2_screen"]')
        path.chmod(0o600)
        assert c.get(url+"&industry=unknown").status_code==422
        assert c.get(url+"&bad=1").status_code==422
        assert c.post(url).status_code==405
        r=c.get(url)
        assert r.headers["cache-control"]=="private, no-store"
        assert r.status_code==200 and r.json()["result"]["matched"]==1000
        assert c.get(url).status_code==429
        path.write_text('[]')
        assert c.get(url).status_code==403


def test_dictionary_and_release(tmp_path,monkeypatch):
    from hashlib import sha256
    from pathlib import Path
    assert screen.dictionary()==json.loads(Path("mcp_server/v2_fields.json").read_text())
    monkeypatch.setattr(release.tempfile,"tempdir",str(tmp_path))
    root=release.stage()
    manifest=json.loads((root/"manifest.json").read_text())
    assert manifest["requires_separate_approval"] and manifest["initial_additions"]==[]
    assert set(manifest["replace"])=={release.ROUTER,release.CLOSED} and len(manifest["require_absent"])==4
    for name,digest in manifest["payload"].items():
        assert sha256((root/"payload"/name).read_bytes()).hexdigest()==digest


def test_closed_periods_real_dates_warmup_and_crossing():
    from tests.test_mcp_p1_local import mock_daily
    from mcp_server.stock_study import _periods
    frame=mock_daily(530)
    # Last Friday is a holiday. Thursday closes the week only with Monday evidence.
    while pd.Timestamp(frame.iloc[-1].trade_date).weekday()!=3:
        frame=frame.iloc[:-1]
    dates=frame.trade_date.tolist()
    class Data:
        code=CODE
        def daily_suffix(self,days):
            return reversed(frame.to_dict("records"))
    stop=dates[-1]
    next_day=(pd.Timestamp(stop)+timedelta(days=4)).strftime("%Y%m%d")
    old=out._trends(_periods(Data(),dates,True),stop)
    now=out._trends(_periods(Data(),dates,True,next_day),stop)
    assert now["periods"]["W"]["as_of"]==stop and old["periods"]["W"]["as_of"]<stop
    assert now["periods"]["W"]["closed_bars"]==old["periods"]["W"]["closed_bars"]+1
    assert "macd_12_26_9" not in now["periods"]["M"]["indicators"]
    assert now["periods"]["D"]["change_from_previous"]["ma20_difference"]>0
    def k(v):
        return {"kdj_9_3_3":dict(k=v,d=50)}
    for a,b,expected in [(49,51,"cross_up"),(51,49,"cross_down"),(49,49,"no_cross"),(50,51,"indeterminate")]:
        assert out._transition(k(a),k(b))["kdj_9_3_3"]["crossing"]==expected


def test_pair_of_closed_ranks_does_not_skip_gaps(partition):
    from tests.test_mcp_research_delivery import NEXT
    cache,_,tail,df=partition
    for k in range(2):
        dt=STAMP+timedelta(days=k)
        day=dt.strftime("%Y%m%d")
        board=tail.parent/("board_"+day+".json")
        data=json.loads((tail.parent/"board_20261221.json").read_text())
        data["date"]=day
        board.write_text(json.dumps(data))
        file=tail.parent/("tail_"+day+".parquet")
        df["trade_date"]=day
        df["industry"]=[f"MOCK{i//100+k}" for i in range(len(df))]
        df.to_parquet(file)
        for f in board,file:
            os.utime(f,(dt.timestamp()-10,)*2)
    dates=pd.date_range(end=NEXT.date(),periods=531)
    folder=cache/"tushare_trade_cal"
    cal=pd.DataFrame(dict(cal_date=dates.strftime("%Y%m%d"),is_open=(dates.weekday<5).astype(int)))
    cal.to_parquet(folder/(cal.cal_date.iloc[0]+"_20261222.parquet"))
    cal.tail(16).to_parquet(folder/"20261207_20270106.parquet")
    now=STAMP+timedelta(days=1)
    response=web.research(cache,"rotation",{},now=now,mock=True)
    v=out.project(dict(response,data_kind="REAL"),"rotation",{},now)
    assert v["entered"]==["MOCK5"] and v["left"]==["MOCK0"] and len(v["retained"])==4
    assert v["retained"][0]["rank_gain"]==1
    assert "PRIVATE" not in str(v)
    tail.rename(tail.with_suffix(".missing"))
    with pytest.raises((ValueError,OSError)):
        web.research(cache,"rotation",{},now=now,mock=True)


def test_busy_read_does_not_block_existing_routes_and_revoke_before_response(tmp_path,monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import mcp_server.v1 as v1
    monkeypatch.setattr(v1,"ENABLED",frozenset({"market"}))
    module=assembled(release.ROUTER)
    state={"close_industry","close_flow"}
    monkeypatch.setattr(web.batch_policy,"current",lambda maximum: state)
    monkeypatch.setattr(web.batch_policy,"read_scopes",lambda maximum,path:{"v2_tail"})
    monkeypatch.setattr(module,"_cache_dir",lambda:tmp_path)
    monkeypatch.setattr(module,"_status",lambda:{"ok":True})
    monkeypatch.setattr(web,"_now",lambda:STAMP)
    monkeypatch.setattr(web,"cached_session",lambda *a:(True,"20261221"))
    started=threading.Event()
    finish=threading.Event()
    def slow(*args,**kwargs):
        started.set()
        assert finish.wait(timeout=4)
        return dict(today_open=True,required_day="20261221")
    monkeypatch.setattr(web,"research",slow)
    app=FastAPI()
    app.include_router(module.make_router(lambda: "MOCK"))
    with TestClient(app) as c, ThreadPoolExecutor(max_workers=4) as pool:
        url="/api/mcp/v2/tail"
        pending=pool.submit(c.get,url)
        try:
            assert started.wait(2)
            assert c.get("/api/mcp/status").status_code==200
            assert all(r.status_code==429 for r in pool.map(c.get,[url]*8))
            state.clear()
        finally:
            finish.set()
        assert pending.result().status_code==403


def test_full_route_matrix_still_matches():
    import re
    from pathlib import Path
    old=Path("docs/MCP_DATA_CAPABILITY_AUDIT_20261221.md").read_text().split("### 选股能力细目")[0]
    doc=Path("docs/MCP_V2_COVERAGE.md").read_text()
    rows=[r for r in doc.splitlines() if re.match(r"^\| [0-9]{2} ",r)]
    assert [r[2:4] for r in rows]==[f"{i:02d}" for i in range(1,58)]
    assert all(len(r.split("|"))==13 and all(c.strip() for c in r.split("|")[1:-1]) for r in rows)
    def routes(table):
        return set(re.findall(r"(POST |PUT |PATCH |DELETE |GET )?`(/[^`]*)`", table))
    assert routes("\n".join(rows))==routes(old) and len(routes(old))==251
