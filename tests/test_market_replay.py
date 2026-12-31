"""Offline acceptance only. No app startup, market feed, private store or notifications."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pandas as pd
import pytest

from app.strategy import market_replay as m
from app.strategy import theme_focus_live as live
from tests.test_rotation_story import DAY, PREV, STAMP, write


def test_replay_cuts_breadth_rank_and_blind_grading():
    subprocess.run(["node", "--test", str(Path(__file__).with_name("market_replay_cases.js"))],
                   timeout=15, check=True)


def clock(h=9, minute=30, sec=28):
    return STAMP.astimezone(m.SHANGHAI).replace(hour=h, minute=minute, second=sec, microsecond=0)


def quotes(at, swing=1):
    return {f'60{i:04d}.SH': dict(price=10+swing*.1, pct_chg=swing, ts=at.timestamp(),
                                   amount=1.e7, personal="PRIVATE")
            for i in range(1000)}


def prepare(monkeypatch, path, at):
    from app import config
    rows = quotes(at)
    factors = {k: dict(name="测试样本"+str(i), industry='甲组' if i < 600 else '乙组')
               for i,k in enumerate(rows)}
    context = (path, at.strftime("%GW%V"), PREV, m.market_state(at,True)["market_state"])
    key = (context,live._versions(*context[:3]))
    monkeypatch.setattr(config,"get_settings",lambda:SimpleNamespace(fullpush_demo=False))
    monkeypatch.setattr(m,"cached_session",lambda *_:(True,PREV))
    monkeypatch.setattr(live,"_inputs",(key,{"样例概念":set(rows)},None,factors,None))
    monkeypatch.setattr(live,"_sample",lambda:(at,rows,{"coverage":{"snapshot_a_shares":1200}}))
    monkeypatch.setattr(m, "_index_sample", lambda _: {})
    return rows


def test_48_actual_buckets_no_auction_no_overnight():
    assert len(set(m.TIMES)) == 48
    assert [m._slot(clock(h,minute)) for h,minute in (
        (9,25),(9,30),(9,31),(9,32),(11,25),(11,30),(12,30),(13,0),(14,55),(14,57),(15,0))
           ]==[None,0,0,None,23,None,None,24,47,None,None]
    assert m._slot(clock(10,1,30)) is None


def test_atomic_private_capture_repeat_and_search(tmp_path,monkeypatch):
    at=clock()
    data=prepare(monkeypatch,tmp_path,at)
    assert m._capture(tmp_path,at)
    stored=tmp_path/m._FOLDER/DAY/'00.frame'
    assert stored.stat().st_mode & 0o077==0
    old=stored.read_bytes()
    data.clear()
    assert m._capture(tmp_path,at) and stored.read_bytes()==old
    assert m.available(tmp_path,at)==[DAY]
    result=m.playback(tmp_path,DAY,'600007',now=clock(10,0))
    assert result['samples']==1 and len(result['missing'])==5
    f=result['frames'][1]
    assert f['n']==1000 and f['total']==1200 and f['net'] is None and f['netN']==0
    assert f['amount']==100 and f['stock']['turnover']==.1
    assert f['stock']['code']=='600007.SH' and f['stock']['age']==0
    assert len(f['sectors'])==2 and f['themes'][0]['n']==1000
    assert 'PRIVATE' not in json.dumps(result) and len(json.dumps(result))<8000
    assert m.playback(tmp_path,DAY,'测试样本7',now=at)['frames'][1]['stock']==f['stock']
    assert m.playback(tmp_path,DAY,now=at)['frames'][1]['stock'] is None
    assert m.playback(tmp_path,DAY,now=at-timedelta(seconds=1))['frames'][1] is None
    assert not m.playback(tmp_path,PREV,now=at)['samples']


def test_freshness_calendar_and_coverage(tmp_path,monkeypatch):
    at=clock()
    data=prepare(monkeypatch,tmp_path,at)
    data['600000.SH']['ts']-=61
    with pytest.raises(ValueError):
        m._capture(tmp_path,at)
    data['600000.SH']['ts']+=1
    monkeypatch.setattr(m,'cached_session',lambda *_:(None,None))
    with pytest.raises(ValueError):
        m._capture(tmp_path,at)
    assert not list(tmp_path.iterdir())


def test_no_demo_no_env_no_disk_space(tmp_path,monkeypatch):
    from app import config
    monkeypatch.delenv('ASTOCK_REPLAY_RECORD',raising=False)
    m.start_if_enabled()
    assert m._thread is None
    at=clock()
    prepare(monkeypatch,tmp_path,at)
    monkeypatch.setattr(m.shutil,'disk_usage',lambda _:SimpleNamespace(free=32))
    with pytest.raises(ValueError):
        m._capture(tmp_path,at)
    monkeypatch.setattr(config,'get_settings',lambda:SimpleNamespace(fullpush_demo=True))
    monkeypatch.setenv('ASTOCK_REPLAY_RECORD','1')
    m.start_if_enabled()
    assert m._thread is None and not m._capture(tmp_path,at)
    assert not list(tmp_path.rglob('*.frame'))


def test_bad_slot_not_a_flat_market_and_no_fill_across_lunch(tmp_path,monkeypatch):
    for at in [clock(11,25),clock(13,0),clock(13,5)]:
        prepare(monkeypatch,tmp_path,at)
        assert m._capture(tmp_path,at)
    folder=tmp_path/m._FOLDER/DAY
    (folder/'24.frame').write_bytes((folder/'23.frame').read_bytes())
    (folder/'20.frame').write_bytes(b'torn')
    r=m.playback(tmp_path,DAY,now=clock(13,30))
    assert r['bad']==[21,25] and r['samples']==2
    assert r['frames'][24]['clock']=='11:25:28' and r['frames'][26]['clock']=='13:05:28'
    assert r['frames'][25] is None and not r['closed']


def test_index_requires_timed_original_price(monkeypatch):
    from app.strategy import realtime_hub
    at=clock(13,0)
    rows={k:dict(ts_code=k,price=101,prev_close=100,pct_chg=1,ts=at.timestamp()) for k in m._INDEX}
    rows['399001.SZ']['ts']-=40  # From before the afternoon session
    rows['000688.SH']['ts']+=.1
    monkeypatch.setattr(realtime_hub,'snapshot',lambda:SimpleNamespace(
        read_l1=lambda _:(rows,{'399006.SZ'})))
    assert m._index_sample(at)=={'上证':1.0}


def test_verified_bars_separate_close_money_from_open(tmp_path):
    codes=[f"60{i:04d}.SH" for i in range(4000)]
    write(tmp_path/"tushare_trade_cal"/"20261206_20270105.parquet",
          pd.DataFrame({"cal_date":[PREV,DAY],"is_open":[1,1]}))
    write(tmp_path/'tushare_stock_basic'/f'{DAY}.parquet',pd.DataFrame(dict(
        ts_code=codes,name='样本',industry=['组甲']*2000+['组乙']*2000)))
    daily=pd.DataFrame(dict(ts_code=codes,trade_date=DAY,open=9.9,close=10.1,pre_close=10.,amount=10000,pct_chg=1.))
    write(tmp_path/'tushare_daily'/f'{DAY}.parquet',daily)
    write(tmp_path/'tushare_moneyflow'/f'{DAY}.parquet',daily.assign(
        buy_elg_amount=1.,sell_elg_amount=0.,buy_lg_amount=1.,sell_lg_amount=1.))
    write(tmp_path/'tushare_index_000001.SH'/f'{DAY}.parquet',
          pd.DataFrame([dict(trade_date=DAY,ts_code='000001.SH',pct_chg=1.)]))
    r=m.playback(tmp_path,DAY,'600000',now=STAMP)
    first,last=r['frames'][0],r['frames'][-1]
    assert first['kind']=='open' and first['up']==0 and first['net'] is first['amount'] is None
    assert not first['indices'] and first['stock']['price']==9.9 and first['stock']['net'] is None
    assert last['kind']=='close' and last['indices']=={'上证':1.} and last['net']==.4
    assert last['amount']==400 and last['up']==4000
    assert last['sectors'][0]['net']==.2
    assert len(r['missing'])==48 and r['samples']==0
    assert m.playback(tmp_path,DAY,now=clock(14,55))['frames'][0] is None
    write(tmp_path/'tushare_daily'/f'{DAY}.parquet',daily.assign(trade_date=PREV))
    assert not any(m.playback(tmp_path,DAY,now=STAMP)['frames'])


def test_protected_page_and_data_no_startup(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app.web import main as web
    settings=SimpleNamespace(cache_dir=tmp_path)
    setattr(settings,"web_password",True)
    monkeypatch.setattr(web, "get_settings", lambda:settings)
    monkeypatch.setattr(web.auth_session,"valid",lambda _:False)
    client=TestClient(web.app,follow_redirects=False)
    assert client.get('/api/market-replay').status_code==401
    assert client.get('/market-replay').status_code in (302,303,307,401)
    monkeypatch.setitem(web.app.dependency_overrides,web.require_auth,lambda:'tester')
    for url in ['/market-replay','/api/market-replay']:
        r=client.get(url)
        assert r.status_code==200 and 'no-store' in r.headers['cache-control']
    assert '盘感训练' in client.get('/market-replay').text
    assert client.get('/api/market-replay?day=../').status_code==400
    assert client.get('/api/market-replay?day=20990101').status_code==400
    assert client.get('/api/market-replay?day=20260629&stock=%3Ctest%3E').status_code==400
    setattr(settings,"web_password",False)
    assert client.get('/api/market-replay').status_code==403
    assert client.get('/market-replay').status_code==403
    assert not list(tmp_path.iterdir())



def test_pin_follows_middle_rank_without_publishing_whole_table():
    rows = quotes(clock())
    fields = {c: {"industry":f'行业{i//50:02d}'} for i,c in enumerate(rows)}
    frame = m._summarize(clock(),rows,fields,{},1000)
    assert len(m._project(frame,None)["sectors"])==13
    pinned=m._project(frame,None,'行业10')
    assert len(pinned['sectors'])==14
    assert [r['rank'] for r in pinned['sectors'] if r['name']=='行业10']==[11]


def test_complete_day_quota_and_mutual_exclusion(tmp_path,monkeypatch):
    for i,key in enumerate(m.TIMES):
        at=clock(int(key[:2]),int(key[-2:]))
        prepare(monkeypatch,tmp_path,at)
        assert m._capture(tmp_path,at)
    record=m.playback(tmp_path,DAY,'600001.SH',now=STAMP)
    assert record["samples"]==48 and record["missing"]==record["bad"]==[]
    assert all(f['clock'][:5]==key and f["stock"]["code"]=="600001.SH"
               for key,f in zip(m.TIMES,record["frames"][1:-1]))
    with m._reader:
        with pytest.raises(BlockingIOError):
            m.playback(tmp_path,DAY,now=STAMP)
    origin=tmp_path/m._FOLDER/DAY/'00.frame'
    original=origin.read_bytes()
    monkeypatch.setattr(m,'_BUDGET',1)
    later=clock()+timedelta(days=1)
    prepare(monkeypatch,tmp_path,later)
    with pytest.raises(ValueError):
        m._capture(tmp_path,later)
    assert origin.read_bytes()==original
