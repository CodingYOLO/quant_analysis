"""Isolated fixtures only. No model, provider calls, personal stores or live market data."""
from datetime import datetime, timedelta
from pathlib import Path
from shutil import which
import sqlite3
import subprocess
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader
import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from app.web import board_research as br, close_panels as cp
from app.strategy import screener

sd = br.sd
NOW = datetime(2026, 6, 25, 18, tzinfo=br.research.SHANGHAI)
DAY = NOW.strftime("%Y%m%d")
DAYS = [(NOW-timedelta(days=n)).strftime("%Y%m%d") for n in reversed(range(90))]
ROOT = Path(__file__).resolve().parents[1]


def test_paired_breadth_and_composite():
    values = np.ones((20, 12))
    values[-2, :2] = 0
    values[-2, 2] = np.nan
    values[-1, 2] = 0
    flags = {n: values for n in cp.PERIODS}
    ret = np.zeros((20, 12))
    ret[-2], ret[-1] = 10, -10
    x = cp._basket(list(range(12)), flags, ret, 12)
    assert x["5"] == [91.67, 12]
    assert x["n5_1"] == 11 and x["d5_1"] == 18.18
    assert x["r5"] == -1 and x["r1"] == -10
    assert x["prev_bias"] == pytest.approx((1.1/1.005-1)*100, abs=.001)
    values[-1, 1:4] = np.nan
    ret[-3:, 1:4] = np.nan
    y = cp._basket(list(range(12)), flags, ret, 12)
    assert y["5"] == [None, 9] and "d5_1" not in y and "r5" not in y


def test_missing_day_breaks_ma(monkeypatch):
    a = SimpleNamespace(days=DAYS)
    close = np.tile(np.arange(90.)[:,None]+10,(1,4001))
    close[-6,0] = np.nan
    close[-2,1] = np.nan
    p = {k:pd.DataFrame(v) for k,v in dict(close=close,pre_close=close,pct_chg=close*0,amount=close*2).items()}
    monkeypatch.setattr(cp,"_grid",lambda *args: pd.concat(p,axis=1))
    _,flags,*_ = cp._price_panel(a,20)
    assert flags[5][-1,0] == 1 and np.isnan(flags[20][-1,0]) and np.isnan(flags[5][-1,1])
    assert flags[60][-1,2] == 1


def test_split_and_missing_limits(monkeypatch):
    a=SimpleNamespace(days=DAYS)
    def limits(a,folder,*args):
        if folder.endswith("_D"):
            raise ValueError
        return pa.table({"limit_times":[1,3,4,5,7]})
    monkeypatch.setattr(cp,"_daily",limits)
    assert cp._limits(a,DAY)==dict(lu=5,ld=None,height=7,b3=1,b4=1,b5=2)


def test_index_prior_close_not_first_close(tmp_path,monkeypatch):
    a=SimpleNamespace(days=DAYS,root=tmp_path,day=DAY,watch=lambda *args:None)
    code='TEST'
    p=tmp_path/("tushare_index_"+code)/(DAY+'.parquet')
    p.parent.mkdir()
    p.touch()
    series=np.arange(90)+100.
    f=pd.DataFrame(dict(ts_code=code,trade_date=DAYS,close=series,pre_close=series-1))
    monkeypatch.setattr(cp,'bounded',lambda *args:SimpleNamespace(to_pandas=lambda:f))
    x=cp._index(a,code,20)
    assert x['cumulative'][0]==pytest.approx(100/169,abs=.001)
    assert x['cumulative'][-1]==pytest.approx(2000/169,abs=.001)
    assert x['ma60'][-1]==159.5
    f.loc[88,'pre_close']=0.5
    with pytest.raises(ValueError):cp._index(a,code,20)


@pytest.mark.parametrize('view', ['matrix','chain','wave','capital','topics','opinion','bad'])
def test_future_or_missing_no_creation(tmp_path,view):
    for date in ('20991231',DAY,'invalid',''):
        result=br.workspace(tmp_path,date,view,'industry','测试',30,NOW)
        assert not result['ok']
    assert list(tmp_path.iterdir())==[]


def test_readonly_topics(tmp_path):
    db=tmp_path/'theme_heat.db'
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE theme_heat_all_in_one (theme_name,trade_date,theme_type,heat_score,money_flow_3d,pct_chg_3d,trend)")
        con.executemany("INSERT INTO theme_heat_all_in_one VALUES ('甲',?,?,?,?,1,'up')",
                        [(DAY,'industry',70,None),(DAY,'concept',40,0),('20991231','industry',99,10)])
        con.execute("CREATE TABLE theme_llm (theme_name,trade_date,theme_type,reason,news_evidence)")
        con.execute("INSERT INTO theme_llm VALUES ('甲',?,'concept','异类','[]')",(DAY,))
    con.close()
    before=db.stat().st_mtime_ns
    themes=br.workspace(tmp_path,'','topics','industry','',30,NOW)
    assert themes['date']==DAY and len(themes['rows'])==1
    detail=br.workspace(tmp_path,DAY,'opinion','industry','甲',30,NOW)
    assert detail['data']['money_flow_3d'] is None and detail['llm'] is None
    assert db.stat().st_mtime_ns==before and list(tmp_path.iterdir())==[db]
    (tmp_path/'theme_heat.db-wal').write_text('pending')
    assert not br.workspace(tmp_path,DAY,'topics','industry','',30,NOW)['ok']


def test_capital_panel_day_source_day_and_no_sum(tmp_path):
    db=tmp_path/'macro.db'
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE macro_daily (trade_date,code,value,as_of,source,ingested_at,is_stale)")
        con.executemany("INSERT INTO macro_daily VALUES(?,?,?,?,'MOCK','2026-06-25 16:05:00',?)",[
            (DAYS[-2],'margin_balance',3,DAYS[-3],0),(DAY,'margin_balance',4,DAYS[-3],0),
            (DAY,'float_release',0,DAY,0),(DAY,'mainflow_total',-1,DAY,0),
            (DAY,'northbound_turnover',50,DAY,1),(DAY,'margin_buy_ratio',55,'20991231',0),
            (DAY,'float_release',50,DAYS[-8],0)])
    con.close()
    x=br._capital(tmp_path,DAY,7)
    assert x['start']==DAYS[-7]
    assert set(x['series'])=={DAY,DAYS[-3]}
    assert x['series'][DAYS[-3]]['margin_balance']['value']==4
    assert set(x['series'][DAY])=={'float_release','mainflow_total'}
    assert x['series'][DAY]['mainflow_total']['value']==-1
    assert x['series'][DAY]['float_release']['value']==0
    with pytest.raises(ValueError):br._capital(tmp_path,DAY,10)


def test_scope_before_screen_missing_negative_and_replaced_close(tmp_path,monkeypatch):
    codes=list('abcdef')
    prices={c:(10,1,50) for c in codes}
    monkeypatch.setattr(sd,'_prices',lambda a:prices)
    monkeypatch.setattr(sd,'_sessions',lambda *args:(DAYS,{}))
    monkeypatch.setattr(sd,'_industry_map',lambda a:{'乙':set(codes[:5])})
    monkeypatch.setattr(br.research.Archive,'check',lambda a:'checked')
    monkeypatch.setitem(screener._FACTOR_INDEX,'offline_neg',dict(col='test',op='false',label='示例'))
    frame=pd.DataFrame(dict(ts_code=codes,close=10,test=[False,True,None,False,False,False],
        rps120=[50,80,95,75,10,100],ma20=9,ma60=8,low20=7,sector_strong=False,
        inst_net_yi=0,roe=12,netprofit_yoy=10))
    monkeypatch.setattr(br,'_factor_rows',lambda a,pool,prices:frame[frame.ts_code.isin(pool)].copy())
    board=dict(day=DAY,kind='industry',name='乙',pool=sd._pool_id(codes[:5],prices))
    body=dict(board=board,date=DAY,factors=['offline_neg'],limit=1)
    result=br.scoped_screen(tmp_path,body,NOW)
    assert result['scope']['total']==5 and result['scope']['eligible']==4
    assert result['count']==3 and result['shown']==1 and result['rows'][0]['ts_code']=='d'
    for extra in [dict(realtime=True),dict(industry='甲'),dict(factors=['invalid']),dict(date=DAYS[-2]),
                  dict(customs=[dict(col='unknown',op='gt',val=1)]),dict(limit=101)]:
        assert not br.scoped_screen(tmp_path,{**body,**extra},NOW)['ok']
    prices['a']=(10,2,50)
    assert not br.scoped_screen(tmp_path,body,NOW)['ok']


def test_template_syntax_and_assets():
    import re
    env=Environment(loader=FileSystemLoader(ROOT/'app/web/templates'),autoescape=True)
    for page in ['sentiment','screener','llm_theme']:
        doc=env.get_template(page+'.html').render(page=page,custom_fields=[],factor_groups=[])
        if which('node'):
            for script in re.findall(r'<script>(.*?)</script>',doc,re.S):
                subprocess.run(['node','--check'],input=script,check=True,text=True)
    for name in ('close_workspace.js','close_wave.js'):
        assert '/static/'+name in doc
        if which('node'):subprocess.run(['node','--check',str(ROOT/'app/web/static'/name)],check=True)


@pytest.mark.skipif(not which('node'),reason="requires Node")
def test_wave():
    subprocess.run(['node',str(ROOT/'tests/close_wave_cases.js')],check=True)



def test_legacy_partial_sum_is_not_proof(tmp_path,monkeypatch):
    ids=list('abcdef')
    monkeypatch.setattr(sd,'_sessions',lambda *args:(DAYS,{}))
    monkeypatch.setattr(br,'_members',lambda *args:(set(ids),'test'))
    monkeypatch.setattr(sd,'_prices',lambda a:{})
    monkeypatch.setattr(br.research.Archive,'check',lambda a:'ok')
    amounts={d:pd.Series([1.0]*6,index=ids) for d in DAYS[-3:]}
    monkeypatch.setattr(br.research,'money',lambda a,d:amounts[d])
    def check(n=6,total=18):
        return br._verify_flow(tmp_path,NOW,DAY,'industry','甲',
                               dict(sample_count=n,money_flow_1d=6,money_flow_3d=total))
    assert check()['prior']==12
    with pytest.raises(ValueError):check(5)
    with pytest.raises(ValueError):check(total=17)
    amounts[DAYS[-2]]=amounts[DAYS[-2]].iloc[:5]
    with pytest.raises(ValueError):check(total=17)


def test_private_routes_closed(tmp_path, monkeypatch):
    import ast
    from fastapi import FastAPI, Request, Depends, HTTPException
    from fastapi.testclient import TestClient
    app=FastAPI()
    cfg=SimpleNamespace(web_password='',cache_dir=tmp_path)
    def auth():
        raise HTTPException(401)
    scope=dict(app=app,require_auth=auth,get_settings=lambda:cfg,Depends=Depends,Request=Request)
    tree=ast.parse((ROOT/'app/web/main.py').read_text())
    routes=[x for x in tree.body if getattr(x,'name','') in ('api_theme_list','api_sentiment','api_screen')]
    assert len(routes)==3
    exec(compile(ast.Module(body=routes,type_ignores=[]),'close_routes','exec'),scope)
    client=TestClient(app)
    def requests():
        return [client.get('/api/theme/list?view=matrix'),client.get('/api/sentiment?view=close&days=20'),
                client.post('/api/screen',json={'board':None})]
    assert all(r.status_code==401 for r in requests())
    app.dependency_overrides[auth]=lambda:'MOCK'
    assert all(r.json()['ok'] is False for r in requests())
    cfg.web_password='offline'
    monkeypatch.setattr(screener,'screen',lambda *a,**kw:pytest.fail('no fallback'))
    assert all(r.json()['ok'] is False for r in requests())
    assert not list(tmp_path.iterdir())



def test_daily_review_uses_preceding_trigger_and_only_complete_future():
    def run(missing=None, resize=False):
        c = np.column_stack([np.arange(41, dtype=float)+100,
                             200-np.arange(41, dtype=float)])
        low = c-1
        low[[21, 22, 30, 40], 0] = c[[21, 22, 30, 40], 0]-5
        amt = np.full(c.shape, 20.)
        amt[20,1] = 10
        adj = np.ones(c.shape)
        if missing is not None:
            c[missing, 0] = np.nan
            amt[missing, 0] = np.nan
            low[missing, 0] = np.nan
        if resize:
            adj[:25] = 0.5
            raw = c/adj
            c = raw*adj
        return cp._swing_windows(DAYS[-41:], ['a','b'], {}, c, low, amt, adj)
    x = run()
    d, k = x['review']['D'], x['review']['K']
    assert (d['total'], d['up'], d['pending'], d['gaps']) == (3, 2, 1, 0)
    assert (k['total'], k['down'], k['pending']) == (1, 1, 0)
    assert d['median'] == round(200*(1/121+1/130), 3)
    assert x['review']['base']['total'] == 40
    assert {r['code']:r['new'] for r in x['rows']} == {'a':True, 'b':False}
    assert run(resize=True)['review'] == x['review']
    broken = run(23)['review']['D']
    assert broken['total'] == broken['gaps'] == 1 and broken['median'] is None
    assert run(19)['eligible'] == 2
    assert next(r for r in run(19)['rows'] if r['code']=='a')['new'] is None
    assert run(20)['eligible'] == 1


def test_daily_volume_threshold_and_repeated_events():
    p = np.arange(41, dtype=float).reshape(-1,1)+100
    low = p-5
    for last, count in [(1,1),(.9999,0)]:
        amt=np.ones_like(p)
        amt[-1]=last
        data=cp._swing_windows(DAYS[-41:],['x'],{},p,low,amt,np.ones_like(p))
        assert len(data['rows'])==count
        assert data['review']['D']['total']==0
