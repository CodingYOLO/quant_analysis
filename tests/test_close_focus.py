"""Synthetic contract checks. No providers, accounts, model calls or actual quotes."""
from datetime import datetime
from pathlib import Path
import json
from shutil import which
import subprocess

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.web import board_research as br, close_focus as cf

NOW = datetime(2026, 7, 30, 20, tzinfo=cf.research.SHANGHAI)
DAY = NOW.strftime("%Y%m%d")
CODE = "0"*6 + ".SZ"


def stock(i, **changes):
    s = dict(code=str(i),name="示例甲",price=10.,ma20=9.,level=10.,volume=.7,guard=9.9,
             high20=11.,net=1.,positive=4,prior=2.,five=3.,amount=3.,pct=1.,
             trend=True,test="缩量收回")
    s.update(changes)
    return s


def evaluate(s, *, tier=None, count=6, up=6):
    x=cf._evaluate([s]+[stock(i) for i in range(1,count)],dict(up=up,n=10),tier)
    assert sum(x["counts"].values())==len(x["rows"])==count
    return x


@pytest.mark.parametrize("changes,expected",[
    ({},"优先复核"),({"name":"*ST示例"},"排除"),({"amount":.99},"等待"),
    ({"volume":None},"待核"),({"name":None},"待核"),({"level":None},"待核"),
    ({"price":9.89},"排除"),({"price":10.31},"等待"),({"high20":10.05},"等待"),
    ({"prior":0,"five":1},"等待"),({"positive":2},"等待"),({"net":-1},"等待"),
    ({"test":"尚未回踩"},"等待"),({"trend":False},"等待"),
    ({"five":None, "prior":None,"positive":None},"待核"),
])
def test_priority_gates(changes, expected):
    s=stock(0,**changes)
    evaluate(s,tier="buy",count=10)
    assert s['status']==expected
    assert bool(s['reasons'])==(expected!="优先复核")


def test_no_self_resonance_and_no_promotion_on_weak_days():
    focus=stock(0,net=11,five=13)
    rest=[stock(i,net=-2,five=0) for i in range(1,6)]
    result=cf._evaluate([focus,*rest],dict(up=7,n=10),"buy")
    assert result["board"]["today"]==1
    assert not focus["peers"] and not result["counts"]["优先复核"]
    assert evaluate(stock(0),tier="avoid")["counts"]["等待"]==6
    assert evaluate(stock(0),up=5)["counts"]["等待"]==6
    y=evaluate(stock(0,five=None,net=None,prior=None),count=9)
    assert y["board"]["positive"] is None and y["counts"]["待核"]==9


def test_missing_peer_flow_at_coverage_boundary():
    # 9/10 meet the raw coverage threshold but 8/9 do not after removing a candidate.
    absent=stock(0,five=None,net=None,prior=None)
    y=evaluate(absent,count=10)
    assert y["board"]["positive"] and y["counts"]["待核"]==10
    assert evaluate(absent,count=11)["counts"]["优先复核"]==10


def test_touch_uses_prior_ma_and_no_ex_day_volume():
    c=np.arange(21,dtype=float)+100
    sample=np.column_stack([c,c+1,c-1,c,np.full(21,100.),np.ones(21)])
    sample[-1]=[118,121,117,120,79,1]
    assert cf._technicals(sample)["test"]=="缩量收回"
    sample[-1,4]=80
    assert cf._technicals(sample)["test"]=="收回待确认"
    sample[-1,2]=118
    assert cf._technicals(sample)["test"]=="尚未回踩"
    sample[-2,5]=2
    assert cf._technicals(sample)["volume"] is None
    sample[-3,0]=np.nan
    assert not cf._technicals(sample)


def test_model_is_separate_and_never_future():
    data=dict(data={"sample_count":7},llm={"tier_llm":"avoid","reason":"MOCK","created_at":"2026-07-30 18:00:00"},
              version="v")
    assert cf._opinion(data,DAY,NOW)["tier"]=="avoid"
    for when in ("2026-07-30 20:00:01","2026-07-30 14:59:59","2026-07-31 15:00:00","invalid"):
        data["llm"]["created_at"]=when
        result=cf._opinion(data,DAY,NOW)
        assert result["tier"] is None and not result["reason"]


def test_chain_lookthrough_and_uncovered():
    assert cf.layer_detail([stock(i) for i in range(4)],4)["status"]=="量价配合"
    parts=[stock(0,net=5),stock(1,net=-2),stock(2,net=-2)]
    assert cf.layer_detail(parts,3)["status"]=="净额依赖单股"
    parts[0]["five"]=None
    assert cf.layer_detail(parts,3)["status"]=="资金待核"
    assert cf.layer_detail(parts,4)["status"]=="价格覆盖不足"
    assert cf.layer_detail([],0)["without"] is None


def write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    pq.write_table(pa.Table.from_pylist(data),path)


def test_news_filter_timestamp_and_exact_mention(tmp_path):
    from types import SimpleNamespace
    now=NOW.replace(year=2032)
    day=now.strftime("%Y%m%d")
    a=SimpleNamespace(root=tmp_path,day=day,now=now)
    write(tmp_path/"ak_cls_news"/(day+".parquet"),[
        {"标题":t,"来源":"MOCK","发布时间":k} for k,t in [
        ("2032-07-30 15:00:00","样本公司发布公告"),("2032-07-30 15:05:00","样本公司发布公告"),
        ("2032-07-31 00:00:00","样本公司未来发布"),("2032-07-30 12:00:00","样本发布"),
        ("2032-07-30T14:00:00+00:00","样本公司晚间发布")]])
    items=cf._headlines(a,[("A",{CODE}),("B",{CODE})],{CODE:"样本公司"})
    assert len(items)==1 and items[0]["after"] and items[0]["layers"]==["A","B"]


def test_capital_events_no_double_count_and_no_names(tmp_path):
    now=NOW.replace(year=2032)
    day=now.strftime("%Y%m%d")
    common=dict(ts_code=CODE,ann_date=day,holder_name="hidden")
    def create(k, rows):
        write(tmp_path/cf.KIND[k][0]/(CODE+"_"+day+".parquet"),rows)
    first=dict(common,in_de='IN',change_vol=10000.,avg_price=10.)
    create("holder",[first,first,dict(first,ann_date='20320731'),
                     dict(first,in_de="DE",change_vol=-12000.,avg_price=None)])
    create("repurchase",[dict(common,proc=p,end_date=day,amount=1e8) for p in ("预案","完成","实施")])
    future=dict(common,float_date='20320829',float_share=10000.,share_type='样例')
    create("release",[future,dict(future,float_date='20320830')])
    result=cf.events(tmp_path,day,30,now)
    assert "hidden" not in json.dumps(result,allow_nan=False)
    holder,buy,release=(result["groups"][k] for k in cf.KIND)
    assert len(holder["rows"])==2 and holder["duplicates"]==holder["invalid"]==1
    assert holder["rows"][0]["amount"]==.001 and holder["rows"][1]["amount"] is None
    assert [r["amount"] for r in buy['rows']]==[None,1.,1.]
    assert len(release["rows"])==1 and release["rows"][0]["volume"]==1.
    assert all(r["checked"]==0 for r in cf.events(tmp_path,"20320729",30,now)["groups"].values())


def test_new_views_no_fallback(tmp_path):
    for what in ["focus","capital","chain","wave"]:
        assert not br.workspace(tmp_path,"20300731",what,"industry","示例",30,NOW)["ok"]
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(not which('node'),reason="needs JavaScript")
def test_file_evidence():
    subprocess.run(['node',str(Path(__file__).with_name("close_focus_cases.js"))],check=True)
