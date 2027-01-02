"""Generated fixtures exercise decisions only. No provider, watch list or model calls."""
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from app.web import sector_desk as sd, sector_study as ss

NOW = datetime(2026,12,31,18,tzinfo=sd.research.SHANGHAI)
DAYS = list(pd.bdate_range(end='20261231', periods=271).strftime('%Y%m%d'))
CODE = '0'*6+'.SZ'


def phase(flow, *, pct=1.4, up=8, ma=75, pressure=1, reported=10, approx=False):
    row=dict(path=flow, approx=approx, reported=reported, up=up, matched=10,
             ma=[80,ma,40], equal_pct=pct, pressure=pressure)
    market=dict(up=50,n=100,equal_pct=.1)
    row['tag']=sd._classify(row,market)
    return sd._phase(row,market),row


@pytest.mark.parametrize('seq,opts,expected',[
    ([1,1,2,2,3],{},'加速'), ([3,3,2,2,2],{},'主升观察'),
    ([-4,1,2,2,1],{},'再启动观察'), ([-1,0,-1,0,4],{},'启动观察'),
    ([1,1,-1,2,1],dict(up=3,pct=.2),'潜伏观察'),
    ([-6,-5,-4,-3,-1],dict(up=2,pct=-1,ma=20),'退潮'),
    ([3,2,1,1,-1],{},'分歧'), ([3,3,2,2,1],dict(pressure=-1),'分歧'),
    ([3,3,2,2,1],dict(reported=12),'待核'), ([1,2,1,3,1],dict(approx=True),'待核'),
    ([None,1,2,2,2],{},'待核'), ([1,1,1,1,1],dict(pressure=None),'待核'),
])
def test_stage(seq,opts,expected):
    assert phase(seq,**opts)[0]==expected


def test_nonoverlap_and_coverage():
    _,r=phase([1,3,-2,4,6])
    assert r['pace']==[2,1,6] and r['balance']==85.71
    prices={i:(1,1,100000) for i in range(10)}
    flows={i:.01 for i in range(9)}
    row={}
    sd._participation(row,set(prices),prices,{}, {},flows,'industry')
    assert row['paired']==9 and row['pressure']==1
    row={}
    flows.pop(0)
    sd._participation(row,set(prices),prices,{}, {},flows,'industry')
    assert row['paired']==8 and 'pressure' not in row
    assert ss._flow_total([{'a':0},{'a':-1}],'a',2)==-1
    assert ss._flow_total([{}, {'a':1}],'a',2) is None


def records(closes):
    return [dict(trade_date=d,open=c,close=c,low=c-.1,high=c+.1,vol=100,adj_factor=1)
            for c,d in zip(closes,DAYS[-len(closes):])][::-1]


def check(raw):
    return ss._technical(CODE,raw,DAYS,NOW,0,-1,1,1,-2)


def test_first_retest_requires_actual_touch_and_enough_days():
    rows=records([10]*269+[12,10.5])
    rows[0].update(low=10.4,vol=79)
    first=check(rows)
    ref=next(x for x in first['refs'] if x['mode']=='年线金叉')
    assert ref['level']==pytest.approx(10.4) and ref['test']=='缩量收回'
    assert '年线金叉' in check(rows[:-1])['missing']
    rows[0].update(low=10.55,close=10.6,open=10.6,high=10.8)
    assert check(rows)['refs'][0]['test']=='尚未回踩'
    rows[0].update(low=10.35,vol=80)
    assert check(rows)['refs'][0]['test']=='收回待确认'
    rows[0].update(adj_factor=1.01,vol=10)
    assert check(rows)['volume'] is None


def test_modes_and_missing_data_are_independent():
    result=check(records([10+i/100 for i in range(75)]))
    assert {'趋势回踩','资金潜伏','相对抗跌'}<=set(result['hits'])
    assert '年线金叉' in result['missing']
    assert '平台突破' in check(records([10]*32+[11,10.2]))['hits']
    bad=records([10]*40)
    bad[2]['adj_factor']=0
    with pytest.raises(ValueError):
        check(bad)


@pytest.mark.parametrize('low,high,close,result', [
    (10.1,10.2,10.2,'尚未回踩'),(9.7,10.1,10,'已收回'),
    (9.7,10.1,9.8,'回踩待收回'),(9.2,9.4,9.3,'结构失守')])
def test_support_zone(low,high,close,result):
    frame=pd.DataFrame([dict(low=low,high=high,close=close)])
    assert ss._pullback(frame,10,band=[9.5,10])==result


def test_observation_timestamp_and_invalidation(monkeypatch):
    def event(day,stage='结构候选'):
        stamp=datetime.strptime(day,'%Y%m%d').replace(tzinfo=sd.research.SHANGHAI)
        return SimpleNamespace(observed=stamp.timestamp(),at=4,label='二买',stage=stage,guard=7)
    events=[event(DAYS[-6])]
    monkeypatch.setattr(ss.desk_chan,'daily_study',lambda *a,**k:
                        dict(segment=dict(notices=events),stroke=dict(notices=[])))
    data=pd.DataFrame(dict(trade_date=DAYS))
    assert not ss._chan(CODE,data,data,NOW)
    events.append(event(DAYS[-3]))
    assert ss._chan(CODE,data,data,NOW)['day']==DAYS[-3]
    events.append(event(DAYS[-1],'失效'))
    assert not ss._chan(CODE,data,data,NOW)


def test_bound_pool_missing_one_does_not_hide_flows(tmp_path,monkeypatch):
    codes=[f'{i:06d}.SZ' for i in range(13)]
    prices={k:(10,1,20-i) for i,k in enumerate(codes)}
    calendar=tmp_path/'calendar'
    calendar.write_text('fixture')
    monkeypatch.setattr(sd,'calendar',lambda *a:(DAYS,{calendar:sd._version(calendar,1024)}))
    monkeypatch.setattr(sd,'_prices',lambda a:prices)
    monkeypatch.setattr(sd,'_industry_map',lambda a:{'示例':set(codes)})
    monkeypatch.setattr(sd,'_names',lambda a:{})
    monkeypatch.setattr(sd.research,'money',lambda a,d:pd.Series({k:1 for k in codes}))
    monkeypatch.setattr(ss.v3_history,'_paired_suffix',lambda a,codes:
                        {k:records([10]*55) for k in codes if k!=CODE})
    q=dict(study='industry',name='示例',date=DAYS[-1],pool=sd._pool_id(codes,prices))
    items=ss._study(tmp_path,q,NOW)['items']
    assert len(items)==12 and items[0]['error'] and items[0]['net20']==20
    assert items[1]['bars']==55 and items[1]['close']==10
    assert len(ss._study(tmp_path,dict(q,page='1'),NOW)['items'])==1
    prices[CODE]=(12,1,50)
    with pytest.raises(ValueError):
        ss._study(tmp_path,q,NOW)


def test_guard_and_bad_params(tmp_path):
    with sd.BUSY:
        assert ss.response(tmp_path,{}).status_code==409
    for q in [{},dict(study='industry',name='示例',date=DAYS[-1],page='-1'),
              dict(study='../',date=DAYS[-1],name='示例')]:
        response=ss.response(tmp_path,q)
        assert response.status_code==422 and 'no-store' in response.headers['cache-control']
