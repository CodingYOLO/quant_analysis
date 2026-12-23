"""Stock-pool V3 delta over the immutable V2 release. Only synthetic partitions here."""
from copy import deepcopy
from datetime import timedelta
import json
import os
import sys
from types import ModuleType

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import pandas as pd
import pytest

import mcp_server
from mcp_server import v3_pool as pool, v3_pool_contract as wire, v2_screen as screen
from scripts import prepare_mcp_pool as release
from tests.test_mcp_research_delivery import daily_files, STAMP
from tests.test_mcp_v2 import make_scan
from tests.test_mcp_context import module

DAY = "20261221"


def selection(n=42,**kwargs):
    return {**wire.DEFAULTS, "symbols":[f"600{i:03d}" for i in range(n)],"keys":[],
            "filters":[],"industry":"","preset":"","limit":n,**kwargs}


def load(name):
    target=ModuleType("pool_candidate")
    target.__file__=str(release.ROOT/name)
    exec(compile(release.assemble()[name],name,"exec"),target.__dict__)
    return target


@pytest.fixture
def candidate(daily_files,monkeypatch):
    cache, paths=daily_files
    path,frame=make_scan(cache,paths)
    frame["name"]=[f"合成{x}" for x in range(len(frame))]
    frame.loc[1,"name"]=frame.loc[0,"name"]
    frame["above_ma20"]=pd.Series(True,index=frame.index,dtype="boolean")
    frame.loc[2,"above_ma20"]=None
    frame.loc[4,"above_ma20"]=False
    frame["rps120"]=frame.rps120.astype(float)
    frame.loc[5,"rps120"]=None
    frame["private"]="SECRET"
    frame.to_parquet(path)
    os.utime(path,(STAMP.timestamp()-20,)*2)
    web=load(release.HANDLER)
    for name,mod in [("v2_screen",load(release.SCREEN)),("v2_readonly",web)]:
        monkeypatch.setattr(mcp_server,name,mod,raising=False)
        monkeypatch.setitem(sys.modules,"mcp_server."+name,mod)
    return web,cache,path


def read(candidate,args):
    web,cache,_=candidate
    raw=web.research(cache,"pool",args,now=STAMP,mock=True)
    assert raw["data_kind"]=="MOCK" and "SECRET" not in str(raw)
    with pytest.raises(ValueError):
        wire.project(raw,args,STAMP,screen.dictionary())
    return dict(raw,data_kind="REAL")  # offline projection fixture only


@pytest.mark.parametrize("size",[42,50,100])
def test_resolution_and_detail(candidate,size):
    args=selection(size,keys=["above_ma20"],filters=["pe_ttm:lt:35"],fields=["pe_ttm"])
    result=wire.project(read(candidate,args),args,STAMP,screen.dictionary())
    assert result["scope_rows"]==size and result["complete_rows"]==size-2
    assert result["candidates"][0]["code"]=="600000.SH"
    assert result["candidates"][0]["metrics"]["pe_ttm"]==10
    decisions={d["code"]:d for d in result["decisions"]}
    assert decisions["600002.SH"]["missing"]==["above_ma20"]
    assert decisions["600004.SH"]["failed"]==["above_ma20"]
    assert decisions["600003.SH"]["evidence"]=={"pe_ttm:lt:35":40}
    assert result["selection"]["steps"][-1]["remaining"]==result["matched"]
    assert result["matched"]>5 and len(decisions)+len(result["candidates"])==size


def test_alias_ambiguity_and_empty_intersection(candidate):
    args=selection(symbols=["合成0","合成3","SH600003","６００００３","999999","600003.SZ"])
    r=wire.project(read(candidate,args),args,STAMP,screen.dictionary())
    assert r["unique_resolved"]==1 and len(r["duplicates"])==2
    assert [item["reason"] for item in r["unresolved"]]==["ambiguous","absent","absent"]
    assert r["candidates"][0]["code"]=="600003.SH"
    args=selection(symbols=["999999"],keys=["above_ma20"])
    r=wire.project(read(candidate,args),args,STAMP,screen.dictionary())
    assert not r["available"] and not r["matched"]
    args=selection(industry="丙")
    r=wire.project(read(candidate,args),args,STAMP,screen.dictionary())
    assert r["scope_rows"]==0 and all(x["status"]=="outside_industry" for x in r["decisions"])


def test_missing_ma_is_unknown_and_medians_use_the_original_scope(candidate):
    path=candidate[-1]
    table=pd.read_parquet(path)
    table["ma20"]=table.ma20.astype(float)
    table.loc[4,"ma20"]=None
    table.to_parquet(path)
    os.utime(path,(STAMP.timestamp()-20,)*2)
    args=selection(8,limit=1,keys=["above_ma20"],filters=["pe_ttm:lt:20"],fields=["pe_ttm"])
    r=wire.project(read(candidate,args),args,STAMP,screen.dictionary())
    assert r["pool_before_filters"]["pe_ttm"]==dict(n=8,median=25)
    assert r["pool_before_filters"]["ma20"]["n"]==7
    assert r["candidates"][0]["comparison"]["above_both_ma"]
    assert r["candidates"][0]["comparison"]["opposite_5d_20d"] is None
    excluded=next(row for row in r["decisions"] if row["code"]=="600004.SH")
    assert excluded["status"]=="incomplete" and not excluded["failed"]


def test_page_identity_and_reload(candidate):
    args=selection(limit=12,sort_by="pe_ttm",ascending=True)
    raw=read(candidate,args)
    def project(body,args=args):
        return wire.project(body,args,STAMP,screen.dictionary())
    first=project(raw)
    assert first["matched"]==42 and len(first["candidates"])==12
    page=dict(args,cursor=first["next_cursor"])
    second=project(read(candidate,page),page)
    assert second["candidates"][0]["rank"]==13
    assert not {r["code"] for r in first["candidates"]}&{r["code"] for r in second["candidates"]}
    with pytest.raises(ValueError):
        changed=dict(page,ascending=False)
        project(read(candidate,changed),changed)
    path=candidate[-1]
    old=path.stat().st_mtime_ns
    table=pd.read_parquet(path)
    table.loc[0,"pe_ttm"]=100
    table.to_parquet(path)
    os.utime(path,ns=(old,old))
    with pytest.raises(ValueError):
        project(read(candidate,page),page)
    assert project(read(candidate,args))["candidates"][0]["code"]!="600000.SH"
    for field,value in (("actual_day","20261218"),("live",True),("required",[])):
        with pytest.raises(ValueError):
            project(dict(raw,**{field:value}))
    with pytest.raises(ValueError):
        wire.project(raw,args,STAMP+timedelta(seconds=31),screen.dictionary())
    bad=deepcopy(raw)
    bad["result"]["rows"][0][0]="600900.SH"
    with pytest.raises(ValueError):
        project(bad)


def test_all_website_predicates_and_presets():
    site=screen.site
    fields=site._CUSTOM_COLS|{f["col"] for f in site._FACTOR_INDEX.values()}|{s for _,s in screen.presets().values()}
    flags={f["col"] for f in site._FACTOR_INDEX.values() if f["op"] in ("true","false")}
    df=pd.DataFrame({k:[True,False]*4 if k in flags else [1,2,3,5,10,24,71,89] for k in fields|set(wire.BASE)})
    df=df.assign(ts_code=[f"60000{i}.SH" for i in range(8)],industry="甲",name="合成")
    schema=screen.dictionary()
    def verify(**opts):
        args=selection(8,**opts)
        p=pool.Plan(args,screen)
        d=dict(p.evaluate(df,(),DAY),factor_rows=4000)
        r=wire.summarize(d,args,schema,DAY)
        old=screen.filter_frame(df,**p.options)
        assert r["matched"]==old["matched"] and [row["code"] for row in r["candidates"][:5]]==old["candidates"]
    for key in schema["keys"]:
        verify(keys=[key])
    for col in schema["fields"]:
        verify(filters=[col+":ge:5"])
    for preset in schema["presets"]:
        verify(preset=preset)


def test_assembly_and_protection(candidate,monkeypatch):
    web,cache,_=candidate
    import mcp_server.v1 as v1
    monkeypatch.setattr(v1,"ENABLED",frozenset({"market"}))
    route=module(release.previous.v2.ROUTER)
    policy=cache/"protected"
    policy.mkdir(mode=0o700)
    monkeypatch.setattr(web,"POLICY",policy/"v2.json")
    monkeypatch.setattr(web,"_now",lambda: STAMP)
    monkeypatch.setattr(route,"_cache_dir",lambda:cache)
    monkeypatch.setattr(web.batch_policy,"current",lambda maximum:{"screen_count","screen_candidates"})
    def auth(request:Request):
        if request.headers.get("x-test")!="mock":
            raise HTTPException(401)
        return "MOCK"
    def app():
        instance=FastAPI()
        instance.include_router(route.make_router(auth))
        return instance
    path=policy/"mcp-pool.json"
    url=wire.PATH
    args=selection()
    encoded=wire.encode(args)
    assert wire.decode(encoded)==args and "600001" not in url
    with TestClient(app()) as client:
        assert client.get(url).status_code==401
        client.headers["x-test"]="mock"
        for file,scope in [(web.POLICY,"v2_screen"),(path,"v3_pool")]:
            assert client.get(url).status_code==403
            file.write_text(json.dumps([scope]))
            file.chmod(0o600)
        assert client.post(url).status_code==405
        assert client.get(url).status_code==422
        assert client.get(url,headers={wire.HEADER:"not valid"}).status_code==422
        assert client.get(url,headers=[(wire.HEADER,encoded)]*2).status_code==422
        client.headers[wire.HEADER]=encoded
        assert client.get(url+"?codes=000001").status_code==422
        response=client.get(url)
        assert response.status_code==200 and "no-store" in response.headers["cache-control"]
        assert len(response.json()["result"]["rows"])==42 and "SECRET" not in response.text
        assert client.get(url).status_code==429
        assert client.get("/api/mcp/v2/scan?keys=above_ma20").status_code==429
    run=web.research
    def revoke(*a,**kw):
        body=run(*a,**kw)
        path.write_text("[]")
        return body
    monkeypatch.setattr(web,"research",revoke)
    with TestClient(app()) as client:
        assert client.get(url,headers={"x-test":"mock",wire.HEADER:encoded}).status_code==403
