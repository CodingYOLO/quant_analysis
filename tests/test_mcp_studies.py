"""Deterministic isolated cache fixtures. REAL flags only exercise projection validation."""
import json
import os
import sys
from types import ModuleType

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import pandas as pd
import pytest

import mcp_server
from mcp_server import v3_research as site, v3_research_contract as wire
from mcp_server import v3_series as series
from scripts import prepare_mcp_studies as release
from tests.test_mcp_context import module
from tests.test_mcp_research_delivery import STAMP, daily_files


def write(path, data):
    path.parent.mkdir(exist_ok=True)
    if isinstance(data,pd.DataFrame):
        data.to_parquet(path,index=False)
    else:
        path.write_text(json.dumps(data))
    when = STAMP.timestamp()-10
    if path.parent.name=="market_vol_curve":
        when = pd.Timestamp(path.stem,tz=STAMP.tzinfo).replace(hour=14,minute=58).timestamp()
    os.utime(path,(when,)*2)


@pytest.fixture
def setup(daily_files):
    cache,paths = daily_files
    days = [p.stem for p in paths]
    web = ModuleType("test_site")
    exec(compile(release.assemble()[release.HANDLER],"candidate","exec"),web.__dict__)
    return web,cache,days


def request(kind,**opts):
    name = next(n for n,v in wire.TOOLS.items() if kind in v)
    args = wire.normalize(name,dict(kind=kind,**opts))
    assert wire.decode(wire.encode(args))==args
    return args


def projection(setup,kind,**opts):
    web,cache,_=setup
    args = request(kind,**opts)
    raw = web.research(cache,"research",args,now=STAMP,mock=True)
    assert raw["data_kind"]=="MOCK"
    with pytest.raises(ValueError):
        wire.project(raw,args,STAMP)
    projected = wire.project(dict(raw,data_kind="REAL"),args,STAMP)
    assert "PRIVATE" not in str(projected) and not projected["live"]
    return projected


def test_six_windows_no_gap_bridging_and_rounded_estimates(setup):
    web,cache,days=setup
    for i,d in enumerate(days[5:],5):
        amount = -5 if i==64 else 1
        write(cache/"sector_diagnosis"/(d+"_L2_v10.json"),
              dict(end=d,level="L2",flow_map=dict(dates=days[i-4:i+1]),
                   sectors=[dict(sector="测试行业",net_today=amount,ma5=60,ma20=61,ma60=51)],
                   flow_rows=[dict(sector="测试行业",kind="行业",n=30,ret5=2,private="PRIVATE",
                                   net_seq=[1,1,1,1,amount],pen_accel=0.1)]))
    r=projection(setup,"industry",window=60)
    row=r["tables"]["sectors"]["rows"][0]
    assert row[3:9]==[-5,-3,-1,4,14,54]
    assert row[9:14]==[60,59,0,59,5]
    assert row[18]=="顶背离"
    assert len(r["tables"]["path"]["rows"])==60
    (cache/"sector_diagnosis"/(days[-8]+"_L2_v10.json")).write_text("{}")
    r=projection(setup,"industry",window=60,names=["测试行业","未识别"])
    assert r["sample"]==0
    assert r["tables"]["sectors"]["rows"][0][5:9]==[-1,None,None,None]
    assert {"history","ranking","selected"}<=set(r["missing"])
    assert "trend" in r["missing"]


def test_dated_sw_rebuild_with_one_absent_archive_does_not_fill_corruption(setup):
    from app.data.moneyflow import MAIN_FLOW_COLS
    _,cache,days=setup
    codes = [f"{i:06}.SZ" for i in range(1,4001)]
    mapping = cache/"tushare_sw_member_hist"/STAMP.strftime("%GW%V.parquet")
    write(mapping,pd.DataFrame(dict(ts_code=codes,in_date=days[0],
          out_date=[days[-7]]+[None]*3999,l2_name="测试行业")))
    os.utime(mapping,(STAMP.replace(hour=14).timestamp(),)*2)
    for i,d in enumerate(days[-10:],len(days)-10):
        if d==days[-7]:
            flow={k:(10.0 if k=="buy_lg_amount" else 0.0) for k in MAIN_FLOW_COLS}
            write(cache/"tushare_moneyflow"/(d+".parquet"),pd.DataFrame(dict(ts_code=codes,trade_date=d,**flow)))
            continue
        write(cache/"sector_diagnosis"/(d+"_L2_v10.json"),
              dict(end=d,level="L2",flow_map=dict(dates=days[i-4:i+1]),
                   sectors=[dict(sector="测试行业",net_today=1)],
                   flow_rows=[dict(sector="测试行业",kind="行业")]))
    r=projection(setup,"industry",window=10)
    assert r["tables"]["rebuilt"]["rows"]==[[days[-7]]]
    assert r["tables"]["sectors"]["rows"][0][6]==pytest.approx(9+3.999)
    write(cache/"sector_diagnosis"/(days[-7]+"_L2_v10.json"),{})
    r=projection(setup,"industry",window=10)
    assert not r["tables"]["rebuilt"]["rows"] and "ranking" in r["missing"]


def test_concept_code_change_breaks_only_affected_series(setup):
    _,cache,days=setup
    names=["概念"+str(i) for i in range(50)]
    for i,d in enumerate(days[-5:]):
        frame=pd.DataFrame(dict(name=names,trade_date=d,ts_code=[str(j) for j in range(50)],
                                net_amount=1.,pct_change=1.))
        if not i:
            frame.loc[0,"ts_code"]="changed"
        write(cache/"ths_concept_flow"/(d+".parquet"),frame)
    write(cache/"sector_diagnosis"/(days[-1]+"_L2_v10.json"),
          dict(level="L2",end=days[-1],flow_map=dict(dates=days[-5:]),
               flow_rows=[dict(sector=s,kind="概念") for s in names]))
    r=projection(setup,"concept",names=names[:2])
    assert r["sample"]==49 and r["expected"]==50
    assert r["tables"]["sectors"]["rows"][0][5] is None
    assert r["tables"]["sectors"]["rows"][1][5]==5
    assert r["tables"]["sectors"]["rows"][1][17]==5.1


def test_concept_breadth_excludes_mismatched_price_and_late_map(setup):
    _,cache,days=setup
    d = days[-1]
    names = ["题材"+str(i) for i in range(50)]
    write(cache/"sector_diagnosis"/(d+"_L2_v10.json"),
          dict(level="L2",end=d,flow_map=dict(dates=days[-5:]),
               flow_rows=[dict(sector=s,kind="概念") for s in names]))
    write(cache/"ths_concept_flow"/(d+".parquet"),pd.DataFrame(dict(name=names,
          trade_date=d,ts_code=[str(j) for j in range(50)],net_amount=1.,pct_change=1.)))
    codes = [f"{i:06}.SZ" for i in range(1,4001)]
    mapping = cache/"ths_concept_members"/STAMP.strftime("%GW%V.parquet")
    write(mapping,pd.DataFrame(dict(concept_name=names[0],member_code=codes[:3])))
    write(cache/"factor_table"/(d+"_v45.parquet"),pd.DataFrame(dict(ts_code=codes,
          close=[8,8,3]+[8]*3997,above_ma5=True,above_ma20=False,
          above_ma60=[True,None]+[False]*3998)))
    write(cache/"tushare_daily"/(d+".parquet"),pd.DataFrame(dict(ts_code=codes,trade_date=d,close=8)))
    r = projection(setup,"concept",names=names[:1],window=1)
    assert "membership" in r["missing"] and not r["tables"]["members"]["rows"]
    os.utime(mapping,(STAMP.replace(hour=14).timestamp(),)*2)
    r = projection(setup,"concept",names=names[:1],window=1)
    assert r["tables"]["members"]["rows"]==[[names[0],3,2,2,100,2,0,1,100]]
    assert "breadth" in r["missing"] and "membership" not in r["missing"]


def test_curve_only_read_after_close_keeps_actual_last_sample(setup):
    web,cache,days=setup
    for d in days[-6:]:
        write(cache/"market_vol_curve"/(d+".json"),{"1456":5e8,"1455":3e8,"1457":4e8})
    r=projection(setup,"market")
    assert r["tables"]["curve"]["rows"]==[["1457",4,4,5,0]]
    assert "14:58" in r["generated_at"] and not r["live"]
    assert "sentiment" in r["missing"] and r["sample"]==1
    args=request("market")
    payload=web.research(cache,"research",args,now=STAMP,mock=True)
    payload["result"]["tables"]["themes"]=[["提前统计",1,"样本"]]
    with pytest.raises(ValueError):
        wire.project(dict(payload,data_kind="REAL"),args,STAMP)
    for d in days[-5:-2]:
        os.utime(cache/"market_vol_curve"/(d+".json"),(STAMP.timestamp()-10,)*2)
    assert projection(setup,"market")["tables"]["curve"]["rows"]==[["1457",4,None,2,None]]


def test_market_same_bucket_no_lunch_or_substitution(setup):
    web,cache,days=setup
    for i,d in enumerate(days[-6:]):
        write(cache/"market_vol_curve"/(d+".json"),{"1030":1e8*(1+i),"1200":9e8,"1300":1e9})
    write(cache/"sentiment"/(days[-3]+"_20261227.json"),dict(dates=days[-3:],
          breadth=dict(all=[50,45,55]),amount=[1,2,3],hot_themes=[dict(theme="合成",count=3,stocks=["合成股"])]))
    r=projection(setup,"market")
    assert r["tables"]["curve"]["rows"]==[["1030",6,3,5,100],["1300",10,10,5,0]]
    assert r["tables"]["sentiment"]["rows"][-1][1:5]==[55,None,None,None]
    assert projection(setup,"market",bucket="1033")["tables"]["curve"]["rows"]==[]
    assert "mainline" in projection(setup,"market",with_mainline=True)["missing"]
    for d in days[-5:-2]:
        write(cache/"market_vol_curve"/(d+".json"),{"1027":1e8})
    assert projection(setup,"market",bucket="1030")["tables"]["curve"]["rows"][0][2:]==[None,2,None]
    archive=site.Archive(cache,STAMP,days)
    path=cache/"market_vol_curve"/(days[-1]+".json")
    archive.watch(path,days[-1],curve=True)
    write(path,{"1030":7e8,"1200":9e8,"1300":1e9})
    with pytest.raises(ValueError):
        archive.check()


def test_stock_indicator_warmup_qfq_and_page_binding(setup):
    web,cache,days=setup
    for d in days:
        write(cache/"tushare_adj_factor"/(d+".parquet"),pd.DataFrame([dict(trade_date=d,ts_code="600001.SH",
                   adj_factor=2 if d==days[-1] else 1)]))
    opts=dict(code="600001.SH",period="D",count=8)
    r=projection(setup,"stock",**opts)
    bars = r["tables"]["bars"]["rows"]
    assert len(bars)==8 and bars[-1][6]==67 and bars[-2][6]==33 and bars[-2][7]==1
    assert bars[-1][8]==pytest.approx((67+33+32.5+32+31.5)/5)
    assert bars[-1][12:14]==[None,None] and bars[-1][-2:]==[None,None]
    assert r["tables"]["levels"]["rows"] and "rps" in r["missing"]
    cursor=r["next_cursor"]
    older=projection(setup,"stock",cursor=cursor,**opts)
    assert older["tables"]["bars"]["rows"][-1][2]==days[-9]
    write(cache/"tushare_adj_factor"/(days[-2]+".parquet"),
          pd.DataFrame([dict(trade_date=days[-2],ts_code="600001.SH",adj_factor=2)]))
    with pytest.raises(ValueError):
        projection(setup,"stock",cursor=cursor,**opts)
    (cache/"tushare_adj_factor"/(days[-1]+".parquet")).unlink()
    with pytest.raises(ValueError):
        projection(setup,"stock",**opts)


def test_streamed_weekly_map_retains_unique_requested_pairs_only(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = tmp_path/"ths_concept_members"/STAMP.strftime("%GW%V.parquet")
    path.parent.mkdir()
    # Repeated identifiers straddle 101 batch boundaries. Keep this fixture small on disk.
    def block(n):
        return pa.table(dict(member_code=pa.array(["600001.SH","000001.SZ",None,"junk","000002.SZ"]+
                                                ["600001.SH"]*(n-5),type=pa.large_string()),
                             concept_name=pa.array(["甲","甲","乙","甲","乙"]+["甲"]*(n-5),
                                                   type=pa.large_string())))
    data = block(16384)
    with pq.ParquetWriter(path,data.schema) as writer:
        for _ in range(101):
            writer.write_table(data)
        writer.write_table(block(1667627-101*16384))
    os.utime(path,(STAMP.replace(hour=14).timestamp(),)*2)
    a = site.Archive(tmp_path,STAMP,[STAMP.strftime("%Y%m%d")])
    assert site.members(a,["甲"])=={"甲":{"600001.SH","000001.SZ"}}
    assert a.member_sample==[[1667627,204]]
    assert site.members(a,["甲","乙"],{"000001.SZ"})=={"甲":{"000001.SZ"}}
    assert a.bytes==path.stat().st_size
    a.check()
    a.deadline = 0
    with pytest.raises(ValueError):
        site.members(a,["甲"])


def test_same_week_fallback_never_combines_members_or_uses_late_map(tmp_path):
    clock=STAMP.replace(hour=14)
    paths=[]
    for folder,name in zip(wire.MAPS,("甲","乙","丙")):
        path=tmp_path/folder/STAMP.strftime("%GW%V.parquet")
        write(path,pd.DataFrame(dict(concept_name=["甲",name],member_code=[
            "600001.SH" if folder==wire.MAPS[0] else "000003.SZ","600001.SH"])))
        os.utime(path,(clock.timestamp(),)*2)
        paths.append(path)
    def archive():
        return site.Archive(tmp_path,STAMP,[STAMP.strftime("%Y%m%d")])
    a=archive()
    assert site.members(a,["甲","乙","丙"])=={k:{"600001.SH"} for k in "甲乙丙"}
    assert a.member_origins==dict(zip("甲乙丙",wire.MAPS))
    assert site.members(archive(),["甲","乙"],{"600001.SH"})=={"乙":{"600001.SH"}}
    os.utime(paths[-1],(STAMP.timestamp(),)*2)
    with pytest.raises(ValueError):
        a.check()
    assert set(site.members(archive(),["甲","乙","丙"]))=={"甲","乙"}


def test_paired_batch_is_one_scan_and_gaps_are_symbol_specific(setup,monkeypatch):
    from mcp_server import v3_history as hist
    _,cache,days = setup
    days = days[-10:]
    codes = ["600001.SH","000001.SZ"]
    for day in days:
        write(cache/"tushare_daily"/(day+".parquet"),pd.DataFrame(dict(
            ts_code=codes,trade_date=day,open=3,high=4,low=2,close=3,vol=9)))
        write(cache/"tushare_adj_factor"/(day+".parquet"),pd.DataFrame(dict(
            ts_code=codes[:1] if day==days[-4] else codes[::-1],trade_date=day,
            adj_factor=[1] if day==days[-4] else [2,1])))
    reads=[]
    original=hist._select_day
    def record(path,*args):
        reads.append(path)
        return original(path,*args)
    monkeypatch.setattr(hist,"_select_day",record)
    a=site.Archive(cache,STAMP,days)
    rows=hist._paired_suffix(a,codes)
    assert len(reads)==len(set(reads))==2*len(days)
    assert [len(rows[c]) for c in codes]==[10,3]
    assert all(x["adj_factor"]==i for i,c in enumerate(codes,1) for x in rows[c])
    a.check()
    path=cache/"tushare_adj_factor"/(days[-1]+".parquet")
    write(path,pd.DataFrame(dict(ts_code=[codes[0]]*2,trade_date=days[-1],adj_factor=1)))
    with pytest.raises(ValueError):
        a.check()
    with pytest.raises(ValueError):
        hist._paired_suffix(site.Archive(cache,STAMP,days),codes)


@pytest.mark.parametrize("bad",["expired","bytes","wrong_day","zero","too_many"])
def test_pair_budget_or_invalid_adjustment_cannot_fall_back(setup,bad):
    from mcp_server import v3_history as hist
    _,cache,days=setup
    for day in days[-3:]:
        write(cache/"tushare_adj_factor"/(day+".parquet"),pd.DataFrame([dict(
            ts_code="600001.SH",trade_date=days[-2] if bad=="wrong_day" else day,
            adj_factor=0 if bad=="zero" else 1)]))
    a=site.Archive(cache,STAMP,days)
    if bad=="expired":
        a.deadline=0
    elif bad=="bytes":
        a.bytes=(480<<20)-1
    with pytest.raises(ValueError):
        if bad=="too_many":
            hist._paired_suffix(a,[f"{n:06}.SZ" for n in range(101)])
        else:
            hist.stock_frame(a,"600001.SH",days)


def test_projected_rps_rejects_duplicate_symbols_wrong_prices_and_timeout(setup):
    from mcp_server import v3_history as hist
    _,cache,days=setup
    codes=[f"{i:06}.SZ" for i in range(4000)]
    for d in days[-3:]:
        write(cache/"factor_table"/(d+"_v45.parquet"),pd.DataFrame(dict(
            ts_code=codes if d!=days[-3] else codes[:-1]+[codes[1]],close=8,
            rps50=60.,rps120=80.)))
    a=site.Archive(cache,STAMP,days)
    want=days[-4:][::-1]
    prices=dict(zip(want,[8,9,8,8]))
    assert hist._rps_page(a,codes[0],want,prices)=={days[-1]:[60.,80.]}
    a.deadline=0
    with pytest.raises(ValueError):
        hist._rps_page(a,codes[0],want,prices)


def test_index_is_not_the_fund(setup):
    web,cache,days=setup
    path=cache/"tushare_index_range"/f"000300.SH_{days[0]}_{days[-1]}.parquet"
    df=pd.DataFrame(dict(ts_code="000300.SH",trade_date=days,open=5,close=5,high=6,low=4,pre_close=5,vol=1))
    write(path,df)
    r=projection(setup,"etf",code="510300.SH")
    assert r["tables"]["fund"]["rows"]==[["510300.SH","000300.SH",None,None,None]]
    assert all(row[0]=="000300.SH" for row in r["tables"]["bars"]["rows"])
    assert {"net_creation","fund_daily","fund_shares"}<=set(r["missing"])
    write(path,df.drop(index=30))
    with pytest.raises(ValueError):
        projection(setup,"index",code="000300.SH")


@pytest.mark.parametrize("kind,params",[
    ("industry",dict(window=True)),("industry",dict(names=["../foo"])),("industry",dict(window=4)),
    ("concept",dict(limit=9)),("market",dict(bucket="1200")),("market",dict(with_mainline=1)),
    ("stock",dict(code="302123.SZ")),("index",dict(code="600001.SH")),("etf",dict(code="000300.SH")),
    ("stock",dict(code="600001.SH",period="D",count=121)),("market",dict(historical_end="20261221"))])
def test_bad_selections(kind,params):
    with pytest.raises(ValueError):
        request(kind,**params)


def test_candidate_only_scoped_and_revocable(setup,monkeypatch):
    web,cache,days = setup
    import mcp_server.v1 as v1
    monkeypatch.setattr(v1,"ENABLED",frozenset({"market"}))
    monkeypatch.setitem(sys.modules,"mcp_server.v2_readonly",web)
    monkeypatch.setattr(mcp_server,"v2_readonly",web,raising=False)
    route=module(release.prior.previous.v2.ROUTER)
    policy=cache/"protected"
    policy.mkdir(mode=0o700)
    monkeypatch.setattr(web,"POLICY",policy/"v2.json")
    monkeypatch.setattr(web,"_now",lambda: STAMP)
    monkeypatch.setattr(route,"_cache_dir",lambda:cache)
    monkeypatch.setattr(web.batch_policy,"current",lambda maximum:{"last_breadth"})
    def auth(request:Request):
        if request.headers.get("x-test")!="mock":
            raise HTTPException(401)
        return "MOCK"
    def app():
        instance=FastAPI()
        instance.include_router(route.make_router(auth))
        return instance
    path=policy/"mcp-studies.json"
    url=wire.PATH
    encoded=wire.encode(request("market"))
    write(cache/"market_vol_curve"/(days[-1]+".json"),{"1030":1e8})
    with TestClient(app()) as client:
        assert client.get(url).status_code==401
        client.headers["x-test"]="mock"
        client.headers[wire.HEADER]=encoded
        for file,scope in [(web.POLICY,"v2_volume"),(path,"v31_market")]:
            assert client.get(url).status_code==403
            file.write_text(json.dumps([scope]))
            file.chmod(0o600)
        assert client.post(url).status_code==405
        assert client.get(url+"?q=x").status_code==422
        assert client.get(url,headers={wire.HEADER:wire.encode(request("market",with_mainline=True))}).status_code==403
        response=client.get(url)
        assert response.status_code==200 and response.headers["Cache-Control"]=="private, no-store"
        assert client.get(url).status_code==429
    run=web.research
    def revoke(*a,**kw):
        body=run(*a,**kw)
        path.write_text("[]")
        return body
    monkeypatch.setattr(web,"research",revoke)
    with TestClient(app()) as client:
        assert client.get(url,headers={"x-test":"mock",wire.HEADER:encoded}).status_code==403
