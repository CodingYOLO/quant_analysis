"""Checks for the personal, offline-only daily chain review."""
import json
import shutil
import subprocess
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.strategy import daily_review as lab
from app.strategy import review_chain as linked
from app.web import daily_review as page


def test_catalog_repeats_are_memberships_not_extra_stocks():
    a = ('甲','600001')
    b = ('乙','000002')
    nodes = [dict(name='前段',leaders=[a,a]), dict(name='后段',leaders=[b,a])]
    chain = dict(name='链',layers=[dict(layer='段',nodes=nodes)])
    codes,names,links = linked._catalog([chain,chain])
    assert codes==['600001.SH','000002.SZ'] and names==['甲','乙']
    assert [x['ids'] for x in links[1]['layers'][0]['nodes']]==[[0],[1,0]]
    nodes[0]['leaders']=[('不在范围','830001')]
    with pytest.raises(ValueError):
        linked._catalog([chain])


def events(hit,close,low=None,benchmark=None,ref=98.):
    n=len(close)
    a=np.full(n,2.)
    return linked._event_rows(np.asarray(hit),np.full(n,ref)*a,np.asarray(close)*a,
                              np.asarray(low if low is not None else close)*a,a,
                              np.zeros(n) if benchmark is None else benchmark)


def test_reserve_nonoverlapping_periods_including_gaps():
    x=np.full(38,100.)
    hits=np.ones(38,dtype=bool)
    x[21]=np.nan
    seq=events(hits,x)
    assert [r[0] for r in seq]==[20,26,32]
    assert seq[0]==[20,None] and seq[1][1:]==[0.,0.,0.,0,0.,0.]
    assert len(events(hits[:-1],x[:-1]))==2
    x[21]=500.
    changed=events(hits,x)
    assert changed[1:]==seq[1:]


@pytest.mark.parametrize('first,broken',[(97.99,1),(98.,0),(97.99999,0),(100.,0)])
def test_path_low_distinct_from_close_and_final_result(first,broken):
    x=np.full(26,100.)
    x[21:]=[first,99.,101.,104.,106.]
    low=x.copy()
    low[22]=89.
    m=np.full(26,1.)
    e,=events(np.ones(26),x,low,m)
    assert e==[20,round(first-100,2),1.,6.,broken,-11.,5.1]
    m[23]=np.nan
    e,=events(np.ones(26),x,low,m)
    assert e[-1] is None and e[3]==6.


def stock_series():
    days=pd.bdate_range('2024-01-01',periods=60).strftime('%Y%m%d').tolist()
    values=dict(open=99.,high=103.,low=98.,close=100.,vol=50.,adj=1.,net=-1.,pct_chg=0.)
    return days,{k:pd.DataFrame({'X':[v]*60},index=days) for k,v in values.items()}


def test_past_is_stable_under_later_adjustments_and_missing_funds():
    days,a=stock_series()
    def emit():
        return linked._series(a,pd.Series(-1.,index=days),{},30,['X'],['甲'],days)[0]
    for i in range(30,60):
        a['adj'].iloc[i,0]=2.
        for k in ['open','high','low','close']:
            a[k].iloc[i,0]/=2
    a['net'].iloc[31,0]=np.nan
    a['close'].iloc[32,0]=51.
    a['pct_chg'].iloc[32,0]=2.
    first=emit()
    assert first['rows'][0][4:6]==[50.,50.]
    assert first['rows'][0][9] is True  # Split in two, unchanged on the common basis.
    assert first['rows'][1][1] is None
    assert first['rows'][2][6]==8 and not first['rows'][2][8]
    assert first['noNet']==list(range(31,36))
    a['adj'].iloc[33,0]=np.nan
    a['close'].iloc[35,0]=120.
    second=emit()
    assert second['rows'][:3]==first['rows'][:3]
    assert second['rows'][3][6] is None and second['rows'][3][4] is None
    assert second['rows'][3][9] is None and second['rows'][4][9] is None
    assert 53 in second['unavailable'] and 54 not in second['unavailable']


def test_personal_extension_does_not_change_site_or_relax_read_limit(tmp_path,monkeypatch):
    with pytest.raises(ValueError):
        page.render(tmp_path,'20240103',chains=True)
    monkeypatch.setattr(lab,'build',lambda *a:dict(frames=[]))
    site=page.render(tmp_path,'20240103')
    assert 'id="chainLens"' not in site and 'id="ledger"' not in site
    assert 'function searchMembers' not in site
    archive=SimpleNamespace(deadline=-1)
    with pytest.raises(ValueError):
        linked.chain_book(archive,list(range(90)),{},{},list(range(65,90)))


def browser_check(script):
    node=shutil.which('node')
    if not node:
        pytest.skip('Node required for local browser-logic checks')
    src=(page._HOME/'templates'/'_daily_chain.html').read_text()
    pure=src[:src.index('const cn=book.chains')]
    subprocess.run([node,'-e',pure+"\nconst assert=require('node:assert/strict');\n"+script],
                   check=True,timeout=8)


def test_unique_chain_and_no_zero_fill():
    browser_check("""
const s=[[1,1],[0,2],[-1,null],[2,3],null].map(row=>({rows:[row]}));
let a=basket([0,1,1,2,3,4],s,0);
assert.deepEqual([a.n,a.total,a.up,a.nf,a.valid,a.top,a.net,a.mid],[4,5,2,3,true,3,null,.5]);
assert.equal(basket([4],s,0).valid,false);
assert.equal(basket([0,1,1],s,0).net,3);
assert.equal(basket([0,4],s,0).valid,false);
assert.deepEqual(uniqueIds([{ids:[2,1,1]},{ids:[1,0]}]),[0,1,2]);
""")


def test_maturity_sample_limit_and_counterexample():
    browser_check("""
const events=[[20,1,2,3,1,-4,2],[26,null],[32,-2,1,4,0,-2,null],[38,1,-2,-3,0,-5,0]];
assert.equal(matured(events,24).usable.length,0);
assert.equal(matured(events,25).hurt,1);
assert.equal(matured(events,31).missing,1);
assert.equal(matured(events,42).median,null);
const m=matured(events,43);
assert.deepEqual([m.usable.length,m.held,m.up,m.median,m.beat,m.benchN],[3,2,2,3,1,2]);
""")


def test_stock_uses_fixed_average_and_own_peer_set():
    browser_check("""
const peers={valid:true,n:4,members:'0,1,2,3',mid:-3};
const a={quote:[1,0,100,1,99],valid:true,peers};
const b={quote:[-2,-1,98,1,97,0,0,'',true,false],valid:true,peers};
assert.equal(verdict(a,b,0),true);
assert.equal(verdict(a,b,1),false);
assert.equal(verdict(a,b,2),false);
const odd={...b,peers:{...peers,members:'1,2,3,5'}};
assert.equal(verdict(a,odd,0),null);
assert.equal(verdict(a,odd,1),false);
assert.equal(verdict(a,{...b,quote:[1,null]},1),null);
assert.equal(verdict(a,{...b,quote:[1,null]},2),null);
""")


@pytest.mark.parametrize('change',[
    {'members':'different'}, {'valid':False}, {'n':7}, {'source':'changed'}
])
def test_next_day_refuses_missing_or_changed_samples(change):
    browser_check("""
const a={members:'prior',valid:true,source:'same',n:10,up:5,mid:-1,net:0};
const b={...a,...""" + json.dumps(change) + """};
for(const metric of [0,1,2])assert.equal(verdict(a,b,metric,-2),null);
assert.equal(verdict(a,null,0,-2),null);
assert.equal(verdict(a,a,0,-2),true);
assert.equal(verdict(a,a,0,-1),false);
assert.equal(verdict(a,a,1,-2),false);
assert.equal(verdict(a,a,2,-2),false);
assert.equal(verdict(a,{...a,net:null},2,-2),null);
assert.equal(verdict(a,{...a,net:null},0,-2),true);
""")
