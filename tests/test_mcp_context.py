"""Offline MOCK files. Exercise the generated route, no live credentials or calls."""
from datetime import timedelta
from hashlib import sha256
import json
import os
from types import ModuleType

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import pandas as pd
import pytest

from mcp_server import context_cache as readers, context_contract as contract, v2_contract, v2_request
from scripts import prepare_mcp_context as release
from tests.test_mcp_research_delivery import daily_files, STAMP
from tests.test_mcp_v2 import make_scan

DAY = "20261221"
PARTS = list(contract.PARTS)


def put(path, df):
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path)
    os.utime(path, (STAMP.timestamp()-10,)*2)


def module(name):
    result = ModuleType("context_candidate")
    result.__file__=str(release.v2.ROOT/name)
    exec(compile(release.assemble()[name], name, "exec"), result.__dict__)
    return result


@pytest.fixture
def full(daily_files):
    cache, paths = daily_files
    path, df = make_scan(cache, paths)
    put(path, df.assign(holder_asof=["20261211","20260630","20261222",None]*1000,
                        holder_days_old=[10,174,-1,None]*1000,
                        holder_chg_pct=-3.0, dtnp_yoy_pos=[21,None,10,21]*1000))
    put(cache/"tushare_daily_basic"/paths[-1].name, df[["ts_code","close"]].assign(
        trade_date=DAY, pe_ttm=[-1,None,20,30]*1000, pb=[0,.5,2,4]*1000))
    for i, p in enumerate(paths[-5:]):
        data = pd.DataFrame(dict(name=[f"MOCK{j}" for j in range(60)],
            company_num=15, trade_date=p.stem, ts_code=[f"885{j:03d}.TI" for j in range(60)],
            net_amount=[(j-30 if i==4 else 30-j) for j in range(60)],
            pct_change=1.0, private="SECRET"))
        put(cache/"ths_concept_flow"/p.name, data)
    seat = pd.DataFrame(dict(ts_code=["600001.SH","600001.SH","600002.SH","600003.SH","600003.SH",
                                      "600004.SH","600004.SH","600005.SH"],
            trade_date=DAY, exalter=["机构专用"]*7+["SECRET"], reason=["a","a","a","b","c","d","d","e"],
            net_buy=[20,-10,-10,17,13,30,30,10], buy=0, sell=0))
    put(cache/"tushare_lhb_inst"/paths[-1].name,seat)
    x = pd.Series(range(100,121),dtype=float)
    for code in list(contract.BENCHMARKS)[:2]:
        put(cache/("tushare_index_"+code)/paths[-1].name, pd.DataFrame(dict(ts_code=code,
            trade_date=[p.stem for p in paths[-21:]], close=x, pre_close=x-1,
            pct_chg=100/(x-1))).iloc[::-1])
    return cache, module(release.HANDLER)


def read(cache, web, parts=PARTS):
    return web.research(cache, "context", dict(parts=parts), now=STAMP, mock=True)


def projected(body, parts=PARTS):
    # Test the REAL receiver checks in memory. MOCK must always be refused as-is.
    args = {"parts": parts}
    with pytest.raises(ValueError):
        v2_contract.project(body, "context", args, STAMP)
    return v2_contract.project(dict(body,data_kind="REAL"), "context", args, STAMP)["parts"]


def test_real_shape_and_denominators(full):
    body = read(*full)
    assert body["data_kind"] == "MOCK" and "SECRET" not in str(body) and "600001" not in str(body)
    raw = body["result"]
    raw["themes"]["leaders"][0]["unexpected"] = "SECRET"
    parts = projected(body)
    assert "SECRET" not in str(parts)
    assert all(r["available"] for r in parts.values())
    indices = parts["indices"]
    assert indices["missing"] == ["399006.SZ"]
    assert indices["series"]["000001.SH"]["ma20"] == 110.5
    assert indices["series"]["000001.SH"]["pct20"] == 20
    lead = parts["themes"]["leaders"][0]
    assert lead["positive_days"] == 1 and lead["prior_rank"] == 60
    assert lead["net5_yi"] < 0 < lead["net_yi"] and lead["pct5"] == 5.1
    assert parts["themes"]["up_and_inflow"] == 29
    seats = parts["seats"]
    assert seats["excluded"] == 2 and seats["positive"] == seats["negative"] == 1
    val = parts["valuation"]
    assert val["median_pe_ttm"] == 25 and val["pb_n"] == 3000 and val["below_book"] == 1000
    quality = parts["quality"]
    assert quality["holder_valid"] == 2000 and quality["recent"] == quality["both"] == 1000
    assert quality["growth_valid"] == 3000 and quality["comparable"] == 1000


def test_stale_or_missing_does_not_fall_back(full):
    cache, web = full
    (cache/"ths_concept_flow/20261217.parquet").unlink()
    path=cache/"tushare_index_000001.SH/20261221.parquet"
    df=pd.read_parquet(path)
    df.loc[df.trade_date.eq(DAY),"pre_close"]=99
    put(path,df)
    future=STAMP.timestamp()+1
    os.utime(cache/"tushare_lhb_inst/20261221.parquet",(future,future))
    p=cache/"tushare_daily_basic/20261221.parquet"
    put(p,pd.read_parquet(p).assign(close=100))
    parts=projected(read(cache,web))
    assert not any(parts[k]["available"] for k in ("themes","valuation","seats"))
    assert parts["quality"]["available"] and "000001.SH" in parts["indices"]["missing"]
    with pytest.raises(ValueError):
        read(cache,web,["themes"])


def test_changed_in_place_and_access_boundary(full,monkeypatch):
    cache, web = full
    raw = read(cache,web)
    raw["result"]["themes"]["up_and_inflow"] = 100
    with pytest.raises(ValueError):
        projected(raw)
    with pytest.raises(ValueError):
        projected(read(cache,web),["themes"])
    raw=read(cache,web)
    raw["actual_day"]="20261218"
    with pytest.raises(ValueError):
        projected(raw)
    raw=read(cache,web)
    raw["result"]["valuation"]["partition_at"]=(STAMP-timedelta(days=1)).isoformat()
    with pytest.raises(ValueError):
        projected(raw)
    path=cache/"tushare_daily_basic/20261221.parquet"
    def moved(f,d):
        data=readers._valuation(f,d)
        os.utime(path,(STAMP.timestamp()-20,)*2)
        return data
    monkeypatch.setitem(readers._READERS,"valuation",moved)
    with pytest.raises(ValueError):
        read(cache,web,["valuation"])


def test_independent_manifest(tmp_path,monkeypatch):
    monkeypatch.setattr(release.tempfile,"mkdtemp",lambda prefix: str(tmp_path))
    manifest=json.loads((release.stage()/"manifest.json").read_text())
    assert manifest["requires_separate_approval"] and not manifest["initial_additions"]
    assert len(manifest["replace"])==2 and len(manifest["require_absent"])==6
    old=release.v2.assemble()
    now=release.assemble()
    assert {name for name in now if old.get(name)!=now[name]} == {*release.EXTRA,release.HANDLER,release.SCREEN}
    assert {k:sha256(v).hexdigest() for k,v in old.items()}==release.v2.TARGET
    with pytest.raises(ValueError):
        v2_request.request("context",{"parts":["themes"]})


def test_auth_and_inflight_revocation(full,monkeypatch):
    import sys
    import mcp_server.v1 as v1
    import mcp_server
    cache, web=full
    monkeypatch.setattr(v1,"ENABLED",frozenset({"market"}))
    monkeypatch.setattr(mcp_server,"v2_readonly",web)
    monkeypatch.setitem(sys.modules,"mcp_server.v2_readonly",web)
    route=module(release.v2.ROUTER)
    policy=cache/"protected"
    policy.mkdir(mode=0o700)
    path=policy/"policy.json"
    monkeypatch.setattr(web,"POLICY",path)
    monkeypatch.setattr(web,"_now",lambda: STAMP)
    monkeypatch.setattr(route,"_cache_dir",lambda:cache)
    monkeypatch.setattr(web.batch_policy,"current",lambda maximum:{"last_breadth"})
    def auth(request: Request):
        if request.headers.get("x-test")!="mock":
            raise HTTPException(401)
        return "MOCK"
    app=FastAPI()
    app.include_router(route.make_router(auth))
    _,url=contract.request("context",{"parts":["indices"]})
    with TestClient(app) as c:
        assert c.get(url).status_code==401
        c.headers["x-test"]="mock"
        assert c.get(url).status_code==403
        path.write_text('["ctx_indices"]')
        path.chmod(0o600)
        assert c.get(url+"&parts=indices").status_code==422
        assert c.get(url+"&parts=themes").status_code==403
        assert c.get(url+"&code=600001.SH").status_code==422
        assert c.post(url).status_code==405
        result=c.get(url)
        assert result.status_code==200 and "no-store" in result.headers["cache-control"]
        assert list(result.json()["result"])==["indices"]
        assert c.get(url).status_code==429
    run=web.research
    def revoke(*args,**kwargs):
        data=run(*args,**kwargs)
        path.write_text('[]')
        return data
    monkeypatch.setattr(web,"research",revoke)
    new_app=FastAPI()
    new_app.include_router(route.make_router(auth))
    with TestClient(new_app) as c:
        assert c.get(url,headers={"x-test":"mock"}).status_code==403


def test_listed_gem_verification_required_for_scan_turnover_and_context(full, monkeypatch):
    import mcp_server
    import sys
    from mcp_server import batch_output
    cache,web=full
    screen=module(release.SCREEN)
    monkeypatch.setattr(mcp_server,"v2_screen",screen)
    monkeypatch.setitem(sys.modules,"mcp_server.v2_screen",screen)
    symbol="302123.SZ"
    path=cache/"factor_table"/(DAY+"_v45.parquet")
    frame=pd.read_parquet(path)
    frame.loc[0,["ts_code","rps120"]]=[symbol,100]
    put(path,frame)
    days=sorted((cache/"tushare_daily").glob("*.parquet"))[-6:]
    for d in days:
        put(d,frame[["ts_code","close"]].assign(trade_date=d.stem,amount=1000))
    args=dict(keys=["rps120_ge70"],industry="",filters=[],preset="")
    def scan():
        return web.research(cache,"scan",args,now=STAMP,mock=True)
    def volume():
        return web.research(cache,"volume",{},now=STAMP,mock=True)
    with pytest.raises(ValueError):
        scan()
    with pytest.raises(ValueError):
        volume()
    basic=frame[["ts_code"]].assign(symbol=frame.ts_code.str[:6],market="创业板",list_date="20250801")
    for d in days:
        file=cache/"tushare_stock_basic"/d.name
        put(file,basic)
        stamp=STAMP.replace(day=int(d.stem[-2:])).timestamp()
        os.utime(file,(stamp,)*2)
    assert volume()["result"]["days"][-1]["included"]==4000
    assert projected(read(cache,web,["quality"]),["quality"])["quality"]["total"]==4000
    body=scan()
    result=v2_contract.project(dict(body,data_kind="REAL"),"scan",args,STAMP)
    assert result["candidates"][0]==symbol and result["matched"]==4000
    body["result"].pop("listed_gem_verified")
    with pytest.raises(ValueError):
        v2_contract.project(dict(body,data_kind="REAL"),"scan",args,STAMP)
    with pytest.raises(ValueError):
        batch_output.symbols_for([symbol],set())
    for bad in (basic.assign(market="主板"),basic.assign(list_date="20270101"),
                pd.concat([basic,basic.head(1)]),basic.assign(symbol="000000")):
        put(file,bad)
        with pytest.raises(ValueError):
            scan()
    put(file,basic)
    os.utime(file,(STAMP.timestamp()-86400,)*2)
    with pytest.raises(ValueError):
        scan()
    with pytest.raises(ValueError):
        readers.verify_equities(cache,["399001.SZ"],DAY,STAMP,{})
