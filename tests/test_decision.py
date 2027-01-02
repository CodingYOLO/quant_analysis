"""Offline fixtures only. Never open a real portfolio, access a provider or run a model."""
import ast
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import time
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

from app.web import decision as home, decision_scan as batch, sector_desk as desk
from tests.test_sector_desk import overlay, ROOT
from tests.test_sector_study import NOW, DAYS, records, check


def test_signed_in_only_and_old_reports(tmp_path, monkeypatch):
    src, templates = overlay(tmp_path)
    if 'def decision_data(' not in src:
        subprocess.run(['git','apply',str(ROOT/'docs/patches/DECISION_ENTRY_20270102.patch')],
                       cwd=tmp_path, check=True)
    for template in ('decision','_decision_card','stock360','index','_report_reader'):
        rel = 'app/web/templates/' + template + '.html'
        shutil.copyfile(ROOT/rel, tmp_path/rel)
    tree = ast.parse((tmp_path/'app/web/main.py').read_text())
    routes = [n for n in tree.body if getattr(n,'name','') in ('decision_data','index')]
    assert len(routes)==2
    app = FastAPI()
    def auth():
        raise HTTPException(401)
    settings = SimpleNamespace(cache_dir=tmp_path, web_password='', report_dir=tmp_path)
    scope = dict(globals(), app=app, templates=templates, get_settings=lambda:settings,
                 require_auth=auth, _CATEGORIES=[])
    exec(compile(ast.Module(body=routes,type_ignores=[]),'routes','exec'),scope)
    client = TestClient(app)
    assert client.get('/').status_code==401
    assert client.get('/api/decision?view=risks').status_code==401
    app.dependency_overrides[auth] = lambda:'test'
    assert client.get('/api/decision?view=risks').status_code==403
    assert 'id="home"' not in client.get('/').text
    settings.web_password = 'test'
    page = client.get('/')
    assert page.status_code==200 and 'no-store' in page.headers['cache-control']
    assert 'id="home"' in page.text and 'href="/?reports=1"' in page.text
    assert 'id="home"' not in client.get('/?reports=1').text
    for script in re.findall('<script>(.*?)</script>',page.text,re.S):
        if shutil.which('node'):
            subprocess.run(['node','--check'],text=True,input=script,check=True)
    for template in ('stock360.html','decision.html'):
        shared = templates.env.get_template(template).render(share_mode=True)
        assert '/api/decision' not in shared and 'id="home"' not in shared
    monkeypatch.setattr(desk,'cached_session',lambda *_:(False,'20200102'))
    monkeypatch.setattr(home,'risks',lambda *_:dict(alerts=1))
    assert client.get('/api/decision?view=risks&date=20200102').status_code==422
    r = client.get('/api/decision?view=risks')
    assert r.json()['alerts']==1 and 'private, no-store' in r.headers['cache-control']


def test_read_only_private_filter(tmp_path):
    from app.strategy.db import _DB_FILENAME
    db = tmp_path/_DB_FILENAME
    with pytest.raises(ValueError):
        home._mine(tmp_path)
    assert not db.exists()
    cx = sqlite3.connect(db)
    cx.execute("CREATE TABLE watchlist(ts_code, stop_loss, owner, is_holding, confidential)")
    cx.executemany("INSERT INTO watchlist VALUES(?,?,?,?,?)",
                   [('a',1,'me',1,'x'),('b',2,'me',0,'y'),('c',3,'other',1,'z')])
    cx.commit()
    cx.close()
    before = db.read_bytes()
    assert home._mine(tmp_path)==[('a',1)]
    assert db.read_bytes()==before


@pytest.mark.parametrize('values,expected',[
    ((None,8,True,1),'资料不足'),((10,None,True,1),'资料不足'),
    ((10,10,None,None),'触及风险线'),((11,9,False,-20),'优先复核'),
    ((11,9,False,None),'留意'),((11,9,True,1),'未触发')])
def test_risk_order(values,expected):
    assert home._risk(*values)[0]==expected


def test_static_space_and_conflict():
    r = dict(close=100,support=(95,97),resistance=(108,109),net5=-1,ret5=3,
             refs=[dict(test='缩量收回',guard=95,why='test')])
    r['space'] = home._space(r)
    assert r['space']['ratio']==pytest.approx(1.6)
    assert home._guidance(r)[0]=='价格与资金背离'
    assert home._guidance(dict(r,close=94))[0]=='支撑失守'
    assert home._space(dict(r,close=95))['ratio'] is None
    assert home._space(dict(r,resistance=None))['ratio'] is None
    assert home._space(dict(r,resistance=(99,101)))['ratio']==0
    assert home._guidance(dict(r,net5=1))[0]=='缩量收回'


def test_only_supported_directions():
    r = dict(tag='优先复核',pool='pool',kind='industry',phase='启动',pressure=5,relative=3,
             name='one',positive=4,up=8,matched=10)
    choices = [r,dict(r,name='two',positive=3,overlap=[['one',.9]]),dict(r,broad=True),
               dict(r,phase='退潮'),dict(r,approx=True),dict(r,pressure=None),dict(r,pool=None)]
    assert [i['name'] for i in home.focus(choices)]==['one']
    assert home.focus(choices[2:])==[]


def test_grid_no_filling():
    symbols = pa.array(['a','b','c'])
    t = pa.table(dict(ts_code=['b','a'],trade_date=['day','day'],vol=[10.,20.]))
    grid = batch.price_grid(t,symbols,'day',['vol'])
    assert list(grid[0,:2])==[20,10] and np.isnan(grid[0,2])
    with pytest.raises(ValueError):
        batch.price_grid(t,symbols,'other',['vol'])
    with pytest.raises(ValueError):
        batch.price_grid(t.take([0,0]),symbols,'day',['vol'])
    rows = np.array([[10,10,10,10,10,2],[10,11,12,10,10,2],[10,10,10,10,10,0]],float).T
    assert batch.adjusted(rows,np.ones(3)).tolist()==[True,False,False]
    assert rows[3,0]==20 and np.isnan(rows[:,1:]).all()


def fixture_tape():
    t = batch.Tape.__new__(batch.Tape)
    t.days = DAYS
    t.codes = [f'{i:06}.SZ' for i in range(20)]
    t.n = len(t.codes)
    t.prices = {c:(10.5,0,i+1) for i,c in enumerate(t.codes)}
    t.market = -1
    t.flows = [dict.fromkeys(t.codes,1) for _ in range(5)]
    t.names = t.industry = {}
    t.groups = {'行业':set(t.codes)}
    raw = records([10]*269+[12,10.5])
    raw[0].update(low=10.4,vol=79)
    matrix = np.array([[r[k] for k in ('open','high','low','close','vol','adj_factor')]
                       for r in raw[::-1]],float)
    t.data = np.repeat(matrix[:,:,None], t.n, axis=2)
    t.rows = {}
    t.count = [len(DAYS)]*t.n
    return t,raw


def test_screen_before_paging_and_reference():
    t,raw = fixture_tape()
    t._classify()
    first,second = [t.page(set(t.codes),'缩量收回',i) for i in range(2)]
    assert first['total']==second['total']==20
    assert first['items'][0]['code']==t.codes[-1]
    assert first['items'][0]['ref']==check(raw)['refs'][0]
    assert len({r['code'] for r in first['items']+second['items']})==20
    t.data[-1,4,:-1] = 81
    t.data[-1,5,0] = 2
    t._classify()
    only = t.page(set(t.codes),'缩量收回',0)
    assert only['eligible']==19 and only['total']==1 and only['items'][0]['code']==t.codes[-1]
    with pytest.raises(ValueError):
        t.page(set(t.codes),'缩量收回',1)


def test_pool_cannot_widen_or_change():
    t,_ = fixture_tape()
    stamp = desk._pool_id(t.codes,t.prices)
    assert t.scope('industry','行业',stamp,NOW)==(set(t.codes),20)
    for args in [('market','行业',''),('other','',''),('industry','行业','wrong')]:
        with pytest.raises(ValueError):
            t.scope(*args,NOW)
    t.groups['行业'].update(['other1','other2','other3'])
    with pytest.raises(ValueError):
        t.scope('industry','行业',stamp,NOW)


def test_file_refresh_invalidates_page(tmp_path):
    t,_ = fixture_tape()
    p = tmp_path/'partition'
    p.write_bytes(b'a')
    t.born = time.monotonic()
    t.absent = set()
    t.versions = {p:batch._version(p,1024)}
    assert t.current()
    original = p.stat()
    time.sleep(.01)
    p.write_bytes(b'b')
    os.utime(p,ns=(original.st_atime_ns,original.st_mtime_ns))
    assert not t.current()


def test_stale_and_busy(tmp_path,monkeypatch):
    monkeypatch.setattr(desk,'cached_session',lambda *_:(False,'20200102'))
    with desk.BUSY:
        assert home.response(tmp_path,dict(view='scan')).status_code==409
    for q in [dict(view='bad'),dict(view='overview',date='29991201'),
              dict(view='scan',mode='unknown'),dict(view='scan',page='-1')]:
        assert home.response(tmp_path,q).status_code==422
    updates = iter([(False,'20200102'),(False,'20200103')])
    monkeypatch.setattr(desk,'cached_session',lambda *_:next(updates))
    monkeypatch.setattr(home,'overview',lambda *_:dict(flag='stale'))
    answer = home.response(tmp_path,dict(view='overview'))
    assert answer.status_code==422 and 'flag' not in json.loads(answer.body)


def test_short_history_preserves_independent_close_and_flows(monkeypatch,tmp_path):
    code = '000000.SZ'
    archive = SimpleNamespace(days=DAYS,check=lambda:'test')
    monkeypatch.setattr(home,'_archive',lambda *a,**k:archive)
    monkeypatch.setattr(desk,'_prices',lambda _: {code:(5,1,100)})
    monkeypatch.setattr(desk,'_names',lambda _: {})
    monkeypatch.setattr(home.research,'money',lambda *_:{code:1})
    monkeypatch.setattr(home.v3_history,'_paired_suffix',lambda *_:{code:[]})
    monkeypatch.setattr(home.diag,'partition',lambda *_:{})
    r = home.card(tmp_path,NOW,DAYS[-1],code)
    assert r['state']=='资料不足' and r['technical_gap'] and 'error' not in r
    assert r['close']==5 and r['net5']==5 and r['space']['ratio'] is None


def test_version_locks_scope_page_and_stock(monkeypatch,tmp_path):
    t,_ = fixture_tape()
    t._classify()
    t.root,t.day,t.revision = tmp_path,DAYS[-1],'opened'
    t.complete,t.checked,t.read = True,'test',271
    t.advance = lambda _:None
    t.current = lambda:True
    monkeypatch.setattr(batch,'_snapshot',t)
    def request(**args):
        return batch.scan(tmp_path,NOW,t.day,args)
    rev = request()['revision']
    assert request(page='1',revision=rev)['page']==1
    with pytest.raises(ValueError):
        request(page='1')
    with pytest.raises(ValueError):
        request(page='1',revision=rev,mode='年线金叉')
    t.revision = 'changed'
    with pytest.raises(ValueError):
        request(page='1',revision=rev)
    with pytest.raises(ValueError):
        home.card(tmp_path,NOW,t.day,t.codes[0],'opened')
