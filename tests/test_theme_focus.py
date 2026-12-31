"""Synthetic/offline only. No credentials, data subscriptions, listeners or personal prices."""
from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import subprocess
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
import pandas as pd

from app.strategy import theme_focus as tf, theme_focus_live as live
from app.web import mcp_readonly as api
from mcp_server import batch_policy, theme_contract as wire
from mcp_server.p0_preview import SHANGHAI, source_status

NOW = datetime(2026, 6, 16, 10, 15, tzinfo=SHANGHAI)
T = NOW.timestamp()
CODES = [f"{600000+i}.SH" for i in range(24)]


def data(gains):
    return {c: dict(ts_code=c, pct_chg=x, price=round(10*(1+x/100), 3), prev_close=10,
                    vol=30, ts=T-1, name="示例", low=9.85, limit_up=11)
            for c,x in zip(CODES,gains)}


def factor(c, sector="软件"):
    return dict(name="样本"+c[:6], close=10, industry=sector, ma20=9.9, ma20_up=True, rps120=95)


def test_full_universe_not_flow_list_and_not_hot_subset():
    p = data([5]*6+[10]*3+[-1]*3+[0]*6)
    groups = {"龙头集中":CODES[6:12], "细分":CODES[:6]+CODES[:2], "跨行业":CODES[:18]}
    f = {c:factor(c, "设备" if i>=12 else "软件") for i,c in enumerate(p)}
    rows = tf.rank_themes(p, groups, f)
    assert rows[0]["theme"] == "细分" and rows[0]["n"] == rows[0]["hot"] == 6
    assert rows[0]["ref"] == 4.75 and rows[0]["excess"] == .25
    other = next(r for r in rows if r["theme"] == "龙头集中")
    assert other["rest"] == -1 and other["limits"] == 3 and other["avg"] == 4.5
    assert len(tf.distinct(rows,10)) == 3
    within = tf.rank_themes(p,groups,f,"设备")
    assert len(within)==1 and within[0]["n"]==within[0]["mapped"]==6
    assert tf.rank_themes(p,groups,f,"不存在")==[]


def test_independent_ranks_retain_nested_concept_and_group_near_duplicates():
    prices = data([4]*6+[20,20,20,-1,-1,-1]+[0]*12)
    groups = {"细分":CODES[:6],"同名群":CODES[:6],"大概念":CODES,"单点":CODES[6:12]}
    result = live.calculate(wire.selection({}),prices,groups,{}, {},page=True)
    assert result["gains"][0]["concept"]=="单点"
    assert result["rows"][0]["median"]==4
    assert len(result["rows"])==3 and len(result["rows"][0]["related"])==1
    assert result["rows"][0]["ref"] is None
    exact = live.calculate(wire.selection({"theme":"细分"}),prices,groups,{}, {})
    assert exact["rows"][0]["theme"]=="细分" and "stocks" not in exact["rows"][0]
    assert not live.calculate(wire.selection({"theme":"不存在"}),prices,groups,{}, {})["rows"]


def test_incomplete_and_inconsistent_quotes():
    p = data([5]*9)
    for i, change in enumerate([dict(ts=T-301),dict(ts=T+1),dict(suspended=True),
                                dict(price=10),dict(vol=0),dict(vol=None),dict(pct_chg=float("nan"))]):
        p[CODES[i]].update(change)
    assert set(tf.price_sample(p.values(),T,T-400)) == set(CODES[7:9])
    assert not tf.price_sample(p.values(),T,T)
    with pytest.raises(ValueError):
        tf.price_sample([p[CODES[7]]]*2,T,T-400)
    assert not tf.rank_themes(p,{"缺行情":CODES, "太少":CODES[:4]}, {})
    p[CODES[0]]["limit_up"]=None
    p[CODES[1]]["limit_up"]=0
    assert tf.rank_themes(data([0]*7), {"边界":CODES[:10]}, {})[0]["n"] == 7


def test_ma_alignment_st_and_retest():
    p = data([1]*8)
    f = {c:factor(c) for c in p}
    f[CODES[0]]["close"]=9
    f[CODES[1]]["ma20_up"]=False
    f[CODES[2]]["rps120"]=None
    f[CODES[3]]["name"]="*ST示例"
    p[CODES[4]]["low"]=9
    p[CODES[5]]["low"]=10.09
    s=tf.shortlist(list(p),p,f)
    assert [r["code"] for r in s["retests"]] == CODES[6:8]
    assert s["leaders"][0]["ma20"] is None and s["core"][0]["code"]==CODES[4]
    assert sum(map(len,s.values())) <= 5


def test_windows_reset_gap_and_common_sample():
    frames = [(T-30*i, "v", dict.fromkeys(CODES,2)) for i in range(60,0,-1)]
    w = tf.intervals(frames,T,"v")
    assert set(w)=={5,15,30}
    assert tf.intervals(frames,T,"new")=={}
    assert not tf.intervals(frames[:-1],T,"v")
    assert not tf.intervals(frames[-9:],T,"v")
    assert not tf.intervals(frames,T+5400,"v")
    assert not tf.intervals(frames,T-60,"v")
    p=data([3]*10)
    row=tf.rank_themes(p,{"题材":CODES[:10]}, {})[0]
    assert tf.display(row,p,{},w,False)["windows"]["15"]["change"] == 1
    w[15]=(900,dict.fromkeys(CODES,4))
    assert tf.display(row,p,{},w,False)["stage"]=="再走强"
    w[5]=(300,dict.fromkeys(CODES[:8],4))
    assert tf.display(row,p,{},w,False)["stage"]=="待积累"


@pytest.mark.parametrize("earlier,later,b,expected",[
    (1.6,1,6,"加速"),(1,.4,6,"扩散"),(.1,.4,0,"初步异动"),(0,.4,0,"再走强"),
    (0,-.1,-6,"分歧"),(-1,-.6,-6,"回落"),(.1,.1,0,"观察")])
def test_stages(earlier,later,b,expected):
    r=dict(up=8,n=10,avg=2,rest=1,windows={"5":dict(change=later,breadth=b,n=10,seconds=300),
                                          "15":dict(change=earlier,n=10,seconds=900)})
    assert tf.stage(r)==expected


def test_large_weekly_files_bound_unique_pairs_and_do_not_merge_sources(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    for order, folder in enumerate(live.MAPS[:2]):
        path = tmp_path / folder / (NOW.strftime("%GW%V") + ".parquet")
        path.parent.mkdir()
        if not order:
            # More than 450k physical rows, split across multiple batches and row groups.
            names = ["题材甲"] * 450010 + ["过大组"] * 901
            codes = CODES[:10] * 45001 + [f"{600000+i}.SH" for i in range(901)]
        else:
            names = ["题材甲"] * 5 + ["题材乙"] * 5
            codes = CODES[10:20]
        pq.write_table(pa.table({"concept_name": names, "member_code": codes}),
                       path, row_group_size=163840)
        os.utime(path, (T-1, T-1))
    versions = live._versions(tmp_path, NOW.strftime("%GW%V"), "20260615")
    groups, stamps = live._read_maps(versions, NOW)
    assert groups == {"题材甲": set(CODES[:10]), "题材乙": set(CODES[15:20])}
    assert set(stamps) == set(live.MAPS[:2])


def make_files(root):
    def put(folder, name, values):
        path=root/folder/(name+".parquet")
        path.parent.mkdir(exist_ok=True)
        pd.DataFrame(values).to_parquet(path, index=False)
        os.utime(path,(T-3600,T-3600))
        return path
    for folder in live.MAPS[:1]:
        put(folder,NOW.strftime("%GW%V"),dict(concept_name=["题材"]*10,member_code=CODES[:10]))
    codes = [f"{600000+i}.SH" for i in range(4000)]
    day="20260615"
    put("tushare_daily",day,dict(ts_code=codes,trade_date=day,close=10.0))
    # The first 10 have live quotes. Keep other prior-close members in their own
    # sector so coverage is tested against the entire file, including missing rows.
    put("factor_table",day+"_v45",[dict(ts_code=c,ma60=8.,ret5=2.,
        **factor(c, "软件" if i < 10 else "未报价组")) for i,c in enumerate(codes)])
    return day


@pytest.fixture
def frame(tmp_path, monkeypatch):
    day=make_files(tmp_path)
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return NOW.astimezone(tz)
    monkeypatch.setattr(live,"datetime",Clock)
    monkeypatch.setattr(live,"_inputs",None)
    monkeypatch.setattr(live,"_page",None)
    monkeypatch.setattr(live,"_share_page",None)
    monkeypatch.setattr(live,"_frames",live.deque(maxlen=72))
    monkeypatch.setattr(api,"_cache_dir",lambda:tmp_path)
    monkeypatch.setattr(api,"_session",lambda now:(True,day))
    import app.config
    monkeypatch.setattr(app.config,"get_settings",lambda:SimpleNamespace(fullpush_demo=False))
    status = dict(data_kind="REAL",**source_status(now=NOW,trade_day=True,running=True,source="全推",
                                            snapshot_updated_at=T-1,fullpush_updated_at=T-1))
    body=dict(data_kind="REAL",source="Web Mushuju L1 only",live=True,provisional=True,
              sample_at_epoch=T,trade_date=NOW.date().isoformat(),status=status)
    monkeypatch.setattr(api,"_sample_status",lambda:status)
    monkeypatch.setattr(api,"_sample",lambda kind:(list(data([1]*10).values()),body))
    return tmp_path,body


def test_partition_and_projection(frame):
    root,body=frame
    live.record()
    assert len(live._frames)==1
    args=wire.selection(dict(with_stocks=True))
    result=live.research(args)
    detail=wire.project(result,args,NOW)
    assert detail["factor_day"]=="20260615" and detail["rows"][0]["stocks"]["retests"]
    assert len(live._frames)==1
    assert live.board_focus()["industries"]["软件"][0]["n"]==10
    (root/"factor_table"/"20260615_v45.parquet").unlink()
    assert live.board_focus()["factor_day"] is None
    assert not live.research(args)["focus"]["rows"][0]["windows"]
    path=next((root/"ths_concept_members").glob("*.parquet"))
    os.utime(path,(T+1,T+1))
    assert live.board_focus()["available"] is False
    live.record()
    assert not live._frames


def test_route_policy_and_no_detail_without_grant(frame,monkeypatch):
    from scripts.prepare_mcp_themes import assemble, ROUTER
    from mcp_server import theme_route
    scopes={"theme_focus"}
    monkeypatch.setattr(batch_policy,"current",lambda ceiling:frozenset({"research"}))
    monkeypatch.setattr(batch_policy,"read_scopes",lambda keys,path:frozenset(scopes) if path==theme_route.POLICY else frozenset())
    router = {}
    exec(compile(assemble(),ROUTER,"exec"),router)
    app=FastAPI()
    app.include_router(router["make_router"](lambda:"owner",features={"market"}))
    client=TestClient(app)
    path=wire.path({})
    assert client.get(path+"&theme=bad").status_code==422
    assert client.get(wire.path(dict(with_stocks=True))).status_code==403
    assert client.get(path+"&junk=1").status_code==422
    r=client.get(path)
    assert r.status_code==200 and "stocks" not in r.json()["focus"]["rows"][0]
    scopes.clear()
    assert client.get(path).status_code==403


def test_templates_render_and_parse(tmp_path):
    root=Path(__file__).resolve().parents[1]/"app/web/templates"
    env=Environment(loader=FileSystemLoader(root), autoescape=True)
    for shared in (True,False):
        name="realtime_share.html" if shared else "realtime.html"
        doc=env.get_template(name).render(share_mode=shared, token="example",page="realtime")
        assert doc.count('id="themeFocus"')==doc.count('href="#themeFocus"')==1
        assert doc.count('id="tfSectorTable"')==doc.count('window.renderThemeFocus=d=>')==1
        if shared:
            assert 'id="intradayDesk"' not in doc and 'href="#intradayDesk"' not in doc
            assert '题材榜单与广度对比' in doc and '题材榜单与个股' not in doc
            assert 'r.stocks[key]' not in doc and '点题材看个股' not in doc
        else:
            assert doc.index('id="rtStatus"') < doc.index('id="themeFocus"') < doc.index('id="rtIndexCard"')
            assert '题材榜单与个股' in doc and 'r.stocks[key]' in doc
        for script in re.findall(r"<script[^>]*>(.*?)</script>",doc,re.S):
            if script.strip():
                subprocess.run(["node","--check"],input=script,text=True,check=True)


def test_reset_lunch_and_stale_on_failure(frame, monkeypatch):
    _, body = frame
    live.record()
    assert live.board_focus()["available"] and live._frames
    body["status"]["source"]="新浪兜底"
    assert not live.board_focus()["available"]
    live.record()
    assert not live._frames
    body["status"]["source"]="全推"
    live.record()
    class Lunch(datetime):
        @classmethod
        def now(cls,tz=None):
            return NOW.replace(hour=12).astimezone(tz)
    monkeypatch.setattr(live,"datetime",Lunch)
    live.record()
    assert not live._frames and not live.board_focus()["available"]


def test_revoke_while_computing(frame, monkeypatch):
    from scripts.prepare_mcp_themes import assemble, ROUTER
    from mcp_server import theme_route
    scopes={"theme_focus"}
    monkeypatch.setattr(batch_policy,"current",lambda ceiling:frozenset({"research"}))
    monkeypatch.setattr(batch_policy,"read_scopes",lambda keys,path:frozenset(scopes) if path==theme_route.POLICY else frozenset())
    def revoke(_):
        scopes.clear()
        return {"forbidden":"do not return partial results"}
    monkeypatch.setattr(live,"research",revoke)
    router = {}
    exec(compile(assemble(),ROUTER,"exec"),router)
    app=FastAPI()
    app.include_router(router["make_router"](lambda:"owner",features={"market"}))
    res=TestClient(app).get(wire.path({}))
    assert res.status_code==503 and "forbidden" not in res.text


def render_focus(shared=False):
    root=Path(__file__).resolve().parents[1]/"app/web/templates"
    env=Environment(loader=FileSystemLoader(root),autoescape=True)
    return env.get_template("_theme_focus.html").render(share_mode=shared)


def test_interaction_and_stale_clear(frame):
    """Run the actual inline JS using a minimal DOM and a synthetic Web response."""
    import json
    view=live.board_focus()
    doc=render_focus()
    code=re.search(r"<script>(.*?)</script>",doc,re.S).group(1)
    driver=DOM_DRIVER
    check="""
window.renderThemeFocus({theme_focus:view});
assert.equal(nodes.tfTable.children.length,1);
assert.match(nodes.tfDetail.text,/示例|样本/);
nodes.tfSector.value='软件';nodes.tfSector.onchange();
assert.match(nodes.tfStatus.text,/软件/);
nodes.tfTable.children[0].children[0].children[0].onclick();
assert.match(nodes.tfDetail.text,/回踩观察/);
window.renderThemeFocus({theme_focus:view,_replay_date:'yesterday'});
assert.equal(nodes.tfDetail.children.length,0);
assert.equal(nodes.tfTable.children.length,0);
window.renderThemeFocus({theme_focus:view});
window.renderThemeFocus(null);
assert.equal(nodes.tfBody.hidden,true);
assert.equal(nodes.tfDetail.text,'');
"""
    subprocess.run(["node"],input=driver+code+"\nconst view="+json.dumps(view)+";"+check,text=True,check=True)


def test_diverging_subtheme_not_lost():
    p=data([9]*7+[0]*3)
    ranking=tf.rank_themes(p,{"窄题材":CODES[:7],"宽题材":CODES[:10]}, {})
    assert len(tf.distinct(ranking,5))==2
    assert ranking[0]["theme"]=="窄题材"
    assert ranking[1]["rest"] < ranking[0]["rest"]-1


def test_no_weakening_on_same_day_replacement(frame):
    root,_=frame
    live.record()
    old=live._frames[-1][1]
    factor=root/"factor_table"/"20260615_v45.parquet"
    new=pd.read_parquet(factor)
    new.loc[0,"close"]=0
    new.to_parquet(factor,index=False)
    os.utime(factor,(T-300,T-300))
    page=live.board_focus()
    assert page["available"] and page["factor_day"] is None
    assert page["rows"][0]["stocks"]["retests"]==[]
    assert old != live._inputs[0]
    assert not page["rows"][0]["windows"]


def test_partial_industry_does_not_compare_mismatched_members():
    p=data([2]*7+[20]*2+[0]*3)
    f={c:factor(c) for i,c in enumerate(p) if i not in (7,8)}
    r=tf.rank_themes(p,{"题材":CODES[:9]},f)[0]
    assert r["avg"]==6 and r["paired_avg"]==2
    assert r["ref_n"]==7 and r["ref"]==1.4 and r["excess"]==.6
    del f[CODES[0]]
    r=tf.rank_themes(p,{"题材":CODES[:9]},f)[0]
    assert r["ref_n"]==6 and r["excess"] is None and r["paired_avg"] is None


def test_window_wire_roundtrip_and_interval_evidence(frame):
    args=wire.selection({})
    live.record()
    _,v,quotes=live._frames[-1]
    live._frames.clear()
    for i in range(60,0,-1):
        live._frames.append((T-i*30,v,dict.fromkeys(quotes,.3)))
    response=wire.project(live.research(args),args,NOW)
    row=response["rows"][0]
    assert row["windows"]["30"]==dict(seconds=1800,n=10,change=.7,strength=.7,breadth=0)
    assert row["stage"]=="初步异动"


def test_sector_can_be_flat_while_security_theme_leads_and_vice_versa():
    # All prices, labels and membership here are synthetic. No privileged name in the scorer.
    groups = {"网络安全": CODES[:6]+CODES[12:16], "办公软件": CODES[6:12]}
    factors = {c: factor(c, "软件开发" if i < 12 else "通信设备") for i,c in enumerate(CODES)}
    prices = data([3]*6 + [-3]*6 + [8]*4 + [0]*8)
    board = live.calculate(wire.selection({}), prices, groups, factors, {}, page=True)
    full = board["rows"][0]
    part = board["industries"]["软件开发"][0]
    assert full["theme"] == part["theme"] == "网络安全"
    assert (full["n"], full["avg"], full["rest"]) == (10, 5, 3.7143)
    assert (part["n"], part["ref"], part["excess"]) == (6, 0, 3)
    # A rising industry and only three strong names are insufficient for broad leadership.
    prices = data([10]*3 + [-2]*3 + [2]*6 + [-1]*4 + [0]*8)
    reverse = live.calculate(wire.selection({"industry":"软件开发"}), prices, groups, factors, {})
    winner, concentrated = reverse["rows"]
    assert winner["theme"] == "办公软件"
    assert concentrated["gain_rank"] == 1 and concentrated["rest"] < 0


def test_race_clears_old_quotes_and_never_uses_a_flow_subset_on_error():
    source=(Path(__file__).resolve().parents[1]/"app/web/templates/_realtime_script.html").read_text()
    js=source[source.index("let _raceMode="):source.index("function dchg(")]
    js+=source[source.index("function clearThemeSnapshot()"):source.index("let _boardDay=")]
    driver="""
const assert=require('node:assert/strict'), SHARE_MODE=false, window={};
const wrap={style:{},firstChild:{}}, sub={};
const $=name=>name==='rtRace'?wrap:sub;
"""
    check="""
_lastBoard={concepts:[{concept:'原榜',avg_pct:9}],theme_focus:{
  available:true,as_of:'10:15:00',gains:[{concept:'独立榜',n:15,avg_pct:3}]}};
assert.equal(_raceData(_lastBoard)[0].name,'独立榜');
clearThemeSnapshot();
assert.deepEqual(_raceData(_lastBoard),[]);
assert.match(wrap.firstChild.textContent,/读取失败/);
assert.match(sub.textContent,/暂无有效快照/);
"""
    subprocess.run(["node"],input=driver+js+check,text=True,check=True)

def test_breadth_uses_unique_names_and_actual_denominators():
    prices = data([5,3,1,0,0,-2,-3,10,2,0,0,0,-1,-2])
    factors = {c:factor(c,"甲" if i<7 or 14<=i<17 else "乙") for i,c in enumerate(CODES[:17])}
    groups = {"重叠一":CODES[:9], "重叠二":CODES[4:14]}
    board = live.calculate(wire.selection({}),prices,groups,factors,{},page=True)
    market = board["market"]
    assert (market["n"],market["up"],market["flat"],market["down"]) == (14,5,5,4)
    assert len(board["sectors"])==2
    sector=next(r for r in board["sectors"] if r["name"]=="甲")
    assert (sector["n"],sector["mapped"],sector["up"],sector["flat"],sector["down"])==(7,10,3,2,2)
    for row in [market]+board["sectors"]+board["rows"]+board["industries"]["甲"]:
        assert row["up"]+row["flat"]+row["down"] == row["n"]
        assert "_codes" not in row and row["windows"]=={}
    assert board["rows"][0]["n"]+board["rows"][1]["n"] > market["n"]
    del prices[CODES[0]]
    board=live.calculate(wire.selection({}),prices,groups,factors,{},page=True)
    assert board["sector_total"]==2 and [s["name"] for s in board["sectors"]]==["乙"]
    assert set(board["industries"])=={"乙"} and board["market"]["flat"]==5


def test_breadth_windows_intersection_and_concentration():
    prices=data([10,9,8,-1,-1,-1,-1,-1,0,0])
    codes=list(prices)
    groups={"集中":codes}
    factors={c:factor(c) for c in codes}
    windows={5:(302,dict.fromkeys(codes[:9],1)),15:(900,dict.fromkeys(codes[:8],0))}
    board=live.calculate(wire.selection({}),prices,groups,factors,windows,page=True)
    for row in [board["market"],board["sectors"][0],board["rows"][0],board["industries"]["软件"][0]]:
        w=row["windows"]["5"]
        assert w["n"]==9 and w["seconds"]==302 and w["breadth"]==-66.667
        assert w["change"]>0 and row["avg"]>0 and row["rest"]<0
        assert "15" not in row["windows"]
    other=live.calculate(wire.selection({}),prices,groups,factors,windows)
    assert set(other)=={"rows","eligible","total"}
    assert not {"flat","down","stocks","_codes"} & set(other["rows"][0])


def test_market_snapshot_denominator_and_sector_failure_isolated(frame):
    root,body=frame
    body["coverage"]={"snapshot_a_shares":13}
    board=live.board_focus()
    assert board["market"]["snapshot"]==13 and board["market"]["n"]==10
    assert board["sector_total"]==2 and len(board["sectors"])==1
    (root/"factor_table"/"20260615_v45.parquet").unlink()
    partial=live.board_focus()
    assert partial["market"]==board["market"] and partial["rows"]
    assert not partial["industries"] and not partial["sectors"] and partial["factor_day"] is None


def test_industry_breadth_visible_beyond_five_and_no_concept_is_invented():
    codes=[f"{600000+i}.SH" for i in range(60)]
    prices={c:dict(ts_code=c,pct_chg=6-i//10,price=10,prev_close=9,ts=T) for i,c in enumerate(codes)}
    factors={c:factor(c,"行业"+str(i//10)) for i,c in enumerate(codes)}
    board=live.calculate(wire.selection({}),prices,{"小组":codes[:5]},factors,{},page=True)
    assert len(board["sectors"])==6 and len(board["industries"])==5
    assert board["sectors"][-1]["name"]=="行业5" and "行业5" not in board["industries"]
    assert board["industries"]["行业0"] and not board["industries"]["行业1"]



DOM_DRIVER="""
const assert=require('node:assert/strict');
class Element {
  constructor(value=''){this.children=[];this.value=value;this.textContent='';}
  appendChild(e){this.children.push(e);}
  replaceChildren(...items){this.children=items;this.value=items[0]?.value || '';}
  contains(){return false;}
  setAttribute(k,v){this[k]=v;}
  getAttribute(k){return this[k];}
  get text(){return this.textContent+this.children.map(x=>x.text).join('');}
}
const nodes={};
function Option(text,value){return new Element(value);}
const document={getElementById:id=>nodes[id]??=new Element(),createElement:()=>new Element()};
const window={};
"""

def test_top_cards_industry_sorting_and_stale_clear():
    import json
    p=data([10,9,8,-1,-1,-1,-1,-1,0,0]+[1]*10)
    f={c:factor(c,"软件开发" if i<10 else "通信") for i,c in enumerate(p)}
    w={5:(300,dict.fromkeys(p,1))}
    groups={"少数拉动":CODES[:10],"多股上涨":CODES[10:20]}
    view=live.calculate(wire.selection({}),p,groups,f,w,page=True)
    view.update(stamp=T,available=True,as_of="10:15",week="示例",sample=len(p),factor_day="示例")
    doc=render_focus()
    code=re.search(r"<script>(.*?)</script>",doc,re.S).group(1)
    check=r"""
window.renderThemeFocus({theme_focus:view});
assert.match(nodes.tfBreadth.text,/市场样本均涨.*上涨 65.0%/);
assert.match(nodes.tfBreadth.text,/均涨第一 · 软件开发/);
assert.equal(nodes.tfCards.children.length,2);
assert.match(nodes.tfCards.children[0].text,/多股上涨/);
const second=nodes.tfCards.children[1];
assert.match(second.text,/30.0%/);
assert.match(second.text,/去前三后未涨/);
assert.match(second.text,/上涨不足半数/);
assert.match(second.text,/均涨抬升、广度收窄/);
second.onclick();
assert.ok(nodes.tfPanel.open);
assert.match(nodes.tfDetail.text,/少数拉动/);
assert.match(nodes.tfDetail.text,/3 \/ 2 \/ 5/);
assert.match(nodes.tfDetail.text,/上涨占比变化-70.00——/);
nodes.tfCompare.open=true;nodes.tfCompare.ontoggle();
assert.match(nodes.tfSectorTable.children[0].text,/软件开发/);
nodes.tfOrder.value='up';nodes.tfOrder.onchange();
assert.match(nodes.tfSectorTable.children[0].text,/通信/);
nodes.tfSectorTable.children[0].children[0].children[0].onclick();
assert.match(nodes.tfStatus.text,/通信 行业内交集/);
assert.equal(nodes.tfCards.children.length,1);
window.renderThemeFocus({theme_focus:{...view,stamp:view.stamp+1,industries:{},sectors:[]}});
assert.match(nodes.tfStatus.text,/已切回跨行业/);
assert.equal(nodes.tfCards.children.length,2);
window.renderThemeFocus(null);
for(const id of ['tfCards','tfBreadth','tfDetail','tfTable','tfSectorTable','tfSector']){
  assert.equal(nodes[id].children.length,0);
}
"""
    subprocess.run(["node"],input=DOM_DRIVER+code+"\nconst view="+json.dumps(view)+";"+check,text=True,check=True)

def test_weighted_breadth_gap_uses_only_the_paired_members_and_complete_sectors():
    p=data([2]*4+[-1]*6+[2]*8+[-1]*2+[1])
    f={c:factor(c,"甲" if i<10 else "乙") for i,c in enumerate(CODES[:20])}
    # Four from the 40% industry, two from the 80% industry, and an unmatched stock.
    g={"主题":CODES[:4]+CODES[10:12]+[CODES[20]]}
    r=live.calculate(wire.selection({}),p,g,f,{},page=True)["rows"][0]
    assert (r["up"],r["n"],r["ref_n"]) == (7,7,6)
    assert r["breadth_compare"]==dict(n=6,up=6,ref=53.3333,gap=46.6667)
    # The second industry now has six valid prices out of ten. Do not drop it
    # and silently recompute the comparison against only industry A.
    for c in CODES[16:20]:
        del p[c]
    r=live.calculate(wire.selection({}),p,g,f,{},page=True)["rows"][0]
    assert r["breadth_compare"] is None and r["n"]==7
