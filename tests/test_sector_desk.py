"""Standalone page candidate. Exercise the overlay without changing the frozen website."""
import ast
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
from shutil import which
import subprocess
from types import SimpleNamespace

from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient
from fastapi.templating import Jinja2Templates
import pytest

from app.web import sector_desk as sd


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 31, 20, 0, tzinfo=sd.research.SHANGHAI)
DAYS = [(NOW-timedelta(days=i)).strftime('%Y%m%d') for i in reversed(range(24))]
DAY = DAYS[-1]


def row(path, **kwargs):
    result = dict(kind='industry', name='测试行业', path=[None]*15+path, approx=False, state='健康上行',
                  ma=[75, 60, 40], up=6, matched=10, mapped=10, reported=10)
    result.update(kwargs)
    result['tag'] = sd._classify(result, dict(up=50, n=100))
    return result


@pytest.mark.parametrize('path,changes,tag', [
    ([1, -1, 2, 1, 4], {}, '优先复核'),
    ([1, -1, 2, 1, 4], dict(up=5), '等扩散'),
    ([1, -1, 2, 1, 4], dict(ma=[70, 50, 40]), '等扩散'),
    ([1, -1, 2, 1, 4], dict(state='顶背离'), '等确认'),
    ([1, -1, 2, 1, 4], dict(broad=True), '宽泛分类'),
    ([1, -1, 2, 1, 4], dict(pct=-1), '等确认'),
    ([1, -1, 2, 1, 4], dict(pct=None), '广度待核'),
    ([1, -1, 2, 1, 4], dict(up=None), '广度待核'),
    ([1, -1, 2, 1, 4], dict(reported=12), '广度待核'),
    ([1, -1, 2, 1, 4], dict(reported=8), '广度待核'),
    ([1, -1, 2, 1, 4], dict(approx=True), '近似序列'),
    ([0, 0, 2, .001, 4], {}, '等确认'),
    ([1, None, 2, 1, 4], {}, '缺历史'),
    ([-2, -1, -2, 1, 4], {}, '接近持平'),
    ([-2, -1, -2, 1, 5], {}, '单日拉动'),
    ([-2, -1, -2, 1, 2], {}, '单日修复'),
    ([1, 1, 1, -2, -1], dict(up=4), '流出收窄'),
    ([1, 1, 1, -2, -1], dict(up=4, pct=1.1), '价资分歧'),
    ([1, 1, 1, -2, -1], {}, '价资分歧'),
    ([1, 1, 1, -2, -3], dict(up=4), '仍在流出'),
])
def test_evidence(path, changes, tag):
    r = row(path, **changes)
    assert r['tag'] == tag
    assert r['twenty'] is None and r['ten'] is None
    if None in path:
        assert r['prior'] is r['positive'] is r['five'] is None
    if tag == '优先复核':
        assert (r['prior'],r['five'],r['positive']) == (3,7,4)


def test_participation_coverage_and_active_not_leaders():
    codes = ['%06d.SZ' % i for i in range(10)]
    prices = {c: (1, i-5, 100-i) for i,c in enumerate(codes[:9])}
    flags = {c:[True, False, None] for c in prices}
    r = dict(ma=[None]*3)
    sd._participation(r,set(codes),prices,flags,{}, {}, 'concept')
    assert (r['up'],r['matched'],r['ma'],r['valid']) == (3,9,[100,0,None],[9,9,0])
    assert [s['code'] for s in r['stocks']] == codes[:2]
    assert all(s['net'] is None and s['pct'] < 0 for s in r['stocks'])
    r = {}
    sd._participation(r,set(codes+['extra']),prices,flags,{}, {}, 'concept')
    assert 'up' not in r and 'stocks' not in r


@pytest.mark.parametrize('same_day', [True, False])
def test_active_stock_money_uses_requested_close_for_both_boards(tmp_path, monkeypatch, same_day):
    """Exercise the real archive reader, including the date guard and the 万元 to 亿元 conversion."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    codes = [f'{i:06d}.SZ' for i in range(4000)]
    path = tmp_path/'tushare_moneyflow'/f'{DAY}.parquet'
    path.parent.mkdir()
    pq.write_table(pa.table({
        'ts_code': codes, 'trade_date': [DAY if same_day else DAYS[-2]]*len(codes),
        'buy_elg_amount': [1000]*len(codes), 'sell_elg_amount': [3000]*len(codes),
        'buy_lg_amount': [12000, 1000]+[0]*(len(codes)-2),
        'sell_lg_amount': [0]*len(codes),
    }), path)
    os.utime(path, (NOW.timestamp(), NOW.timestamp()))
    a = sd.research.Archive(tmp_path, NOW+timedelta(days=1), DAYS)
    prices = {c: (10, 1, 20-i) for i,c in enumerate(codes[:6])}
    monkeypatch.setattr(sd, '_prices', lambda a: prices)
    mapping = {'甲': set(prices)}
    monkeypatch.setattr(sd, '_industry_map', lambda a: mapping)
    monkeypatch.setattr(sd.research, 'members', lambda a, names: mapping)
    boards = {k: {'甲': {'ma': [None]*3}} for k in ('industry','concept')}
    sd._context(a, boards)
    for board in boards.values():
        active = board['甲']['stocks']
        assert [r['code'] for r in active] == codes[:2]
        assert [r['net'] for r in active] == ([1.0, -.1] if same_day else [None, None])
    assert path in a.versions
    a.check()


@pytest.mark.parametrize('date',['../../foo','20261232','2026-123-1','20270101','2026-12-31'])
def test_no_future_or_unsafe_days(tmp_path, date):
    assert 'error' in sd.desk(tmp_path, date, now=NOW.replace(hour=14))
    assert not list(tmp_path.iterdir())


def test_close_read_only_with_changed_diagnosis(tmp_path,monkeypatch):
    doc = dict(end=DAY,date=DAY,level='L2',flow_map=dict(dates=DAYS[-5:]),n_total=1,
               sectors=[dict(sector='甲',n=20,net_today=2,net5=6,state='中性',ma20=90)],
               flow_rows=[dict(kind='行业',sector='甲',n=20,f1d=2,net5=6,net_seq=[1,1,1,1,2])])
    monkeypatch.setattr(sd.research,'diagnosis',lambda a,d:doc)
    a=sd.research.Archive(tmp_path,NOW,DAYS)
    r=sd._industry(a)['甲']
    assert r['approx'] and r['path'][-5:] == [1,1,1,1,2]
    doc['flow_rows'][0]['net_seq'][0]=9
    assert sd._industry(a)['甲']['path'][-5] is None
    doc['date']=DAYS[-2]
    with pytest.raises(ValueError):
        sd._industry(a)


def test_theme_match_and_namespaces(monkeypatch,tmp_path):
    a=sd.research.Archive(tmp_path,NOW,DAYS)
    key=('industry','同名')
    score={key:{'heat_score':70}}
    news={key:dict(score_llm=88,heads='["甲公司测试公告"]',
                   sources='[{"site":"示例报","date":"2026-12-31","title":"甲公司测试公告"}]')}
    monkeypatch.setattr(sd.brief,'_themes',lambda *args:(score,{},news,(0,0,0,0)))
    boards={'industry':{'同名':{}},'concept':{'同名':{}}}
    sd._heat(a,boards)
    assert boards['industry']['同名']['news']=='示例报《甲公司测试公告》'
    assert not boards['concept']['同名']
    news[key]['sources']=news[key]['sources'].replace('31','30')
    sd._heat(a,boards)
    assert not boards['industry']['同名']['news']


def test_partial_and_no_reread(tmp_path,monkeypatch):
    calendar=tmp_path/'fixture'
    calendar.write_text('test version')
    monkeypatch.setattr(sd,'_sessions',lambda *args:(DAYS,{calendar:sd._version(calendar,1024)}))
    monkeypatch.setattr(sd,'_industry',lambda a: (_ for _ in ()).throw(ValueError()))
    monkeypatch.setattr(sd,'_concept',lambda a:{'甲':dict(path=[1]*20,approx=False,pct=1,ma=[None]*3)})
    r=sd.desk(tmp_path,DAY,now=NOW)
    assert r['market'] is None and r['rows'][0]['tag']=='广度待核'
    def update(a):
        calendar.write_text('changed during read')
        return {}
    monkeypatch.setattr(sd,'_industry',update)
    assert 'error' in sd.desk(tmp_path,DAY,now=NOW)
    with sd.BUSY:
        assert '另一份' in sd.desk(tmp_path,DAY,now=NOW)['error']


def overlay(tmp_path):
    import shutil
    tpl = tmp_path/'app/web/templates'
    tpl.mkdir(parents=True)
    for rel in ['app/web/main.py','app/web/templates/base.html','app/web/templates/sector_desk.html']:
        shutil.copyfile(ROOT/rel,tmp_path/rel)
    src=tmp_path/'app/web/main.py'
    if 'def sector_desk_page(' not in src.read_text():
        subprocess.run(['git','apply',str(ROOT/'docs/patches/SECTOR_DESK_20270101.patch')],
                       check=True,cwd=tmp_path)
    if 'from app.web.sector_study import response' not in src.read_text():
        subprocess.run(['git','apply',str(ROOT/'docs/patches/SECTOR_STUDY_20270102.patch')],
                       check=True,cwd=tmp_path)
    return src.read_text(), Jinja2Templates(directory=str(tpl))


def test_login_render_and_executable_js(tmp_path,monkeypatch):
    src,templates=overlay(tmp_path)
    tree=ast.parse(src)
    route,=[n for n in tree.body if getattr(n,'name','')=='sector_desk_page']
    app=FastAPI()
    settings=SimpleNamespace(cache_dir=tmp_path,web_password='')
    def auth():
        raise HTTPException(401)
    scope=dict(globals(),app=app,templates=templates,get_settings=lambda:settings,require_auth=auth)
    exec(compile(ast.Module(body=[route],type_ignores=[]),'sector_desk_route','exec'),scope)
    client=TestClient(app)
    assert client.get('/sector-desk').status_code==401
    assert client.get('/sector-desk?study=concept').status_code==401
    app.dependency_overrides[auth]=lambda:'test'
    assert client.get('/sector-desk').status_code==403
    settings.web_password='local-test'
    assert client.get('/sector-desk?study=industry').status_code==422
    r=client.get('/sector-desk?date=not-a-day')
    assert '校验未通过' in r.text and 'id="sd-data"' not in r.text
    data = dict(day=DAY,rows=[row([1]*5,name='</script><script>bad()')],market=None,updated={},
                dates=DAYS[-5:],checked='test')
    monkeypatch.setattr(sd,'desk',lambda *args:data)
    r=client.get('/sector-desk')
    assert r.status_code == 200 and 'no-store' in r.headers['cache-control']
    assert r.text.count('href="/sector-desk"')==2 and '</script><script>bad()' not in r.text
    for route in ['industry','concept','diagnosis']:
        assert f'href="/{route}"' in r.text
    for script in re.findall('<script>(.*?)</script>',r.text,re.S):
        if which('node'):
            subprocess.run(['node','--check'],input=script,text=True,check=True)
    raw=re.search('id="sd-data">(.*?)</script>', r.text,re.S)[1]
    assert json.loads(raw)['rows'][0]['name']==data['rows'][0]['name']
    base=templates.env.get_template('base.html')
    assert '/sector-desk' not in base.render(share_mode=True,page='industry')
    assert '← 板块全景' in base.render(page='industry')


def browser_fixture(tmp_path):
    """Test-only view of the same template. Do not load the site's other pages or its chat client."""
    _, templates = overlay(tmp_path)
    demo = []
    for kind in ('industry','concept'):
        paths = ([8,9,-6,4,38],[-21,-12,6,-3,49],[-42,1,-8,8,32],
                 [4,-2,1,5,-9],[1,-3,1,-5,-2],[-9,13,2,-3,4])
        for i, path in enumerate(paths):
            name = ('行业' if kind=='industry' else '概念')+'甲乙丙丁戊己'[i]+'（示例）'
            stocks = [dict(code='示例A',name='样本甲',pct=3.5,net=1.2),
                      dict(code='示例B',name='样本乙',pct=-1.2,net=-.7)]
            demo.append(row(path,name=name,state=None,up=4 if i==4 else 6,kind=kind,
                            stocks=stocks,heat=80-i,delta=-1,ai=75,pool='a'*24,
                            relative=1.5,pressure=1,phase='主升观察' if i==0 else '等待确认',pace=[sum(path[:2])/2,sum(path[2:4])/2,path[-1]],paired=10))
    data = dict(rows=demo, updated={}, checked='界面测试', day=DAY,
                dates=['20261225','20261228','20261229','20261230',DAY],market=dict(n=100,up=50))
    html = templates.env.get_template('sector_desk.html').render(
        desk=data, page='sector_desk', request=SimpleNamespace(query_params={'date':DAY}))
    html = html.replace('历史复算','MOCK · 仅界面测试').replace('<script src="/static/chat.js"></script>','')
    html = re.sub(r'<link [^>]*>', '', html)
    return html.replace('</head>', '<style>nav,#aic-btn,#sd form,#sd .links{display:none}</style></head>')


def test_browser_fixture(tmp_path):
    html=browser_fixture(tmp_path)
    assert 'MOCK · 仅界面测试' in html and '<script src=' not in html
    assert 'sector-desk' in html and '样本甲' in json.loads(
        re.search('id="sd-data">(.*?)</script>',html,re.S)[1])['rows'][0]['stocks'][0]['name']
    if which('node'):
        subprocess.run(['node','--check',str(ROOT/'tests/sector_desk_cases.js')], check=True)
