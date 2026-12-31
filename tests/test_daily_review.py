"""Offline-only review tests. No live service, user database, credential or network access."""
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import HTTPException

from app.strategy import daily_review as lab
from app.web import daily_review as page


@pytest.mark.parametrize('prior,now,expected',[
    (-3,-1,'流出收窄'),(-3,1,'由负转正'),(0,1,'零转流入'),(0,-1,'零转流出'),(2,1,'流入收窄'),
    (2,-1,'由正转负'),(1,0,'净额为零'),(None,1,'缺对照'),(-1,None,'缺对照')])
def test_sign_is_separate_from_improvement(prior,now,expected):
    assert lab.flow_state(now,prior)==expected


def row(net=1,up=6,mid=.2):
    return dict(name='行业',n=10,net=net,up=up,mid=mid,ma5=80,n5=10)


@pytest.mark.parametrize('sample,expected',[
    ([row(-1,2,-.1)]*5,'退潮'),
    ([row()]*4+[row(-1)],'分歧'),
    ([row()]*4+[row(1,9,3)],'高潮'),
    ([row()]*5,'主升'),
    ([row(1,3,-1)]*4+[row(2,7,1)],'扩散'),
    ([row(-1)]*4+[row()],'启动'),
    ([row(1,5,0)]*5,'潜伏'),
    ([row(1,5,0)]*4+[row(None)],'待核'),
    ([row()]*4+[dict(row(),n=7)],'待核')])
def test_stage_requires_evidence(sample,expected):
    assert lab.phase(sample)[0]==expected


def test_history_does_not_bridge_missing_days_or_reclassifications():
    seq = [dict(sectors=[row()],mapping='历史') for _ in range(14)]
    seq[5]['sectors']=[]
    seq[12]['mapping']='周档'
    lab.annotate(seq)
    assert seq[4]['sectors'][0]['net5']==5
    for i in (6,12,13):
        r=seq[i]['sectors'][0]
        assert not r['priorRank'] and not r['net5'] and r['phase'][0]=='待核'
    seq[7]['sectors'][0]['mid']=-9
    assert seq[4]['sectors'][0]['phase'][0]=='主升'


def test_no_zero_fill_or_denominator_swap():
    codes=['%06d'%k for k in range(6)]
    frame=pd.DataFrame(dict(pct_chg=[-1,-1,-1,0,1,9],net=[.1,.1,.1,None,.2,.1]),index=codes)
    ma=pd.Series([None,1,1,1,0,0],index=codes)
    r,=lab._sector_rows(frame,{},dict.fromkeys(codes,'X'),ma,ma)
    assert (r['nf'],r['net'],r['n20'],r['ma20'],r['up'],r['n'])==(5,None,5,60.,2,6)
    assert (r['mid'],r['rest'],r['top']['code'])==(-.5,-.4,codes[-1])
    assert lab._sector_rows(frame.iloc[:4],{},dict.fromkeys(codes,'X'),ma,ma)==[]


def test_changing_sample_size_is_not_flow_acceleration():
    seq = [dict(sectors=[row()],mapping='同一分类') for _ in range(5)]
    seq[-1]['sectors'][0].update(n=15,net=2)
    lab.annotate(seq)
    r=seq[-1]['sectors'][0]
    assert r['state']=='缺对照' and r['phase'][0]=='待核'
    assert r['net5'] is None and r['priorRank'] is None


def test_ambiguous_members_and_fallback_categories_are_not_counted_twice():
    a,b='600001.SH','000002.SZ'
    assigned, excluded = lab._unique_members({
        '甲':[a,a,b,'600001.SZ'],'乙':[b],next(iter(lab.JUNK_L2)):[a]
    })
    assert assigned=={a:'甲'} and excluded=={b}


def raw_study():
    days=pd.bdate_range('2026-01-05',periods=26).strftime('%Y%m%d').tolist()
    x=pd.DataFrame(dict(open=100.,close=100.,high=101.,low=99.,vol=30.,adj=1.,net=0.),index=days)
    x.loc[days[21]:,lab.BAR[:4]]=50.
    x.loc[days[21]:,'adj']=2.
    return days,x


def test_blind_prefix_and_stop_before_positive_finish():
    days,x=raw_study()
    def attempt():
        return lab._case(0,days,20,x,'600001.SH','示例','行业',97,'')
    q,a=attempt()
    assert a['returns']==[0.]*5 and a['broken'] is None
    x.loc[days[21],['close','low']]=[48.,45.]
    x.loc[days[25],['close','high']]=[53.,55.]
    q2,b=attempt()
    assert q==q2 and len(q['bars'])==21 and q['bars'][-1][0]==days[20]
    assert b['touch']==b['broken']==1 and b['adverse']==-10
    assert b['returns'][-1]==6 and b['bucket']=='up' and b['grades']['up']['exact']
    x.loc[days[21],'close']=49.
    assert attempt()[1]['broken'] is None and attempt()[1]['touch']==1
    x.drop(days[23],inplace=True)
    assert attempt()==(q,None)


def test_missing_adj_does_not_switch_to_unadjusted():
    days,x=raw_study()
    x.loc[days[12],'adj']=None
    with pytest.raises(ValueError):
        lab._case(1,days,20,x,'600001.SH','示例','行业',97,'')


def test_end_and_cache_protection(tmp_path):
    now=datetime(2026,7,31,15,1,tzinfo=lab.SHANGHAI)
    for end in ('20260731','20260801','20260230','../../','20260729'):
        with pytest.raises((ValueError,OSError)):
            lab.build(tmp_path,end,now)
    assert not list(tmp_path.iterdir())
    p=tmp_path/'sample'
    p.write_bytes(b'old')
    archive=lab.Archive(tmp_path,datetime.now(lab.SHANGHAI),['20200101'])
    archive.watch(p,'20200101')
    p.write_bytes(b'changed')
    with pytest.raises(ValueError):
        archive.check()


def test_web_auth_demo_busy_and_no_unrequested_io(tmp_path,monkeypatch):
    settings=SimpleNamespace(web_password=False,fullpush_demo=False,cache_dir=tmp_path)
    def status(end='20260101'):
        with pytest.raises(HTTPException) as err:
            page.private_page(settings,end)
        return err.value.status_code
    assert status()==403
    settings.web_password=True
    settings.fullpush_demo=True
    assert status()==403
    settings.fullpush_demo=False
    with page._BUSY:
        assert status()==409
    assert status('abc')==status('20990101')==400
    assert status()==422
    monkeypatch.setattr(page,'render',lambda *a:'ok')
    assert 'no-store' in page.private_page(settings,'20260101').headers['cache-control']
    assert not list(tmp_path.iterdir())


def test_output_does_not_inject_or_overwrite(tmp_path,monkeypatch):
    marker='</script><script>alert(1)</script>'
    monkeypatch.setattr(lab,'build',lambda *a:dict(label=marker))
    root=tmp_path/'cache'
    f=tmp_path/'private.html'
    page.export(root,'20260101',f)
    body=f.read_text()
    assert not f.stat().st_mode&0o077 and marker not in body
    assert 'connect-src' in body and 'src="/static/' not in body
    assert 'src="/static/echarts.min.js"' in page.render(root,'20260101')
    with pytest.raises(FileExistsError):
        page.export(root,'20260101',f)
    with pytest.raises(ValueError):
        page.export(root,'20260101',Path('app/web/static/day.html'))

def test_similar_stages_mature_only_at_playhead():
    import shutil
    import subprocess
    node=shutil.which('node')
    if not node:
        pytest.skip('Node required for browser calculation check')
    src=(page._HOME/'templates'/'daily_review.html').read_text()
    function=src[src.index('function historyRows('):src.index('function compareStage(')]
    test="""
const assert=require('node:assert/strict');
const frames=[0,1,2,3,4,5,6].map(i=>({day:i,mapping:'a',sectors:[
  {name:'X',n:10,phase:[i?'启动':'观察'],mid:i===2?10:i===3?-10:0},
  {name:'Y',n:10,phase:[i?'启动':'观察'],mid:1}
]}));
const maps=frames.map(f=>new Map(f.sectors.map(r=>[r.name,r])));
const check=end=>historyRows(frames,maps,end,'启动','X');
assert.equal(check(1)[1].length,0);
assert.equal(check(2)[1].length,1);
assert.equal(check(3)[3].length,0);
assert.equal(check(4)[3].length,1);
assert.equal(check(4)[5].length,0);
assert.ok(Math.abs(check(4)[3][0].ret+1)<1e-8);
assert.ok(Math.abs(check(4)[3][0].dd+10)<1e-8);
assert.equal(historyRows(frames,maps,6,'启动',null)[5].length,2);
assert.equal(historyRows(frames,maps,6,'待核',null)[5].length,0);
frames[5].sectors[0].n=4;
assert.equal(check(6)[5].length,0);
frames[3].mapping='b';
assert.equal(check(6)[3].length,0);
assert.equal(check(6)[1].length,1);
maps[2].delete('X');
assert.equal(check(6)[1].length,0);
"""
    subprocess.run([node,'-e',function+test],check=True,timeout=8)
