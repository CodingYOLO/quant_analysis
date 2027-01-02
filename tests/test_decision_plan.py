"""Plan eligibility, past-only references, and failure isolation. No private data."""
import math
import pytest

from app.web import decision as home, decision_plan as plan, decision_scan, sector_desk
from tests.test_decision import fixture_tape


@pytest.fixture
def data(monkeypatch,tmp_path):
    t,_ = fixture_tape()
    t.index = {code:i for i,code in enumerate(t.codes)}
    t.names = dict.fromkeys(t.codes,'示例')
    t._classify()
    t.root,t.day,t.complete,t.revision = tmp_path,t.days[-1],True,'one'
    t.versions = {}
    t.current = lambda: True
    monkeypatch.setattr(decision_scan,'_snapshot',t)
    monkeypatch.setattr(plan,'_current',None)
    return t


def level_data(t,code):
    return dict(entry_zone=dict(low=10,high=10.2),resistance=[dict(low=12,high=13)])


def board(t,kind):
    return dict(kind=kind,name='示例',matched=len(t.codes),pool=sector_desk._pool_id(t.codes,t.prices))


def session(t,versions=None):
    evidence = {k:{'示例':set(t.codes)} for k in ['industry','concept']}
    evidence['versions'] = versions or {}
    return plan.bind(t.root,t.day,[board(t,k) for k in ['industry','concept']],
                     evidence,dict(up=6,n=10),1)['brief']


def combine(t,key):
    return plan.combine(t.root,t.day,key,t.revision,home._space)


@pytest.mark.parametrize('up,change,outcome',[(5,10,'weak'),(7,None,'unknown'),(7,-1,'thin'),(7,0,'open')])
def test_market_gate(data,up,change,outcome,monkeypatch):
    climate = plan.environment(dict(up=up,n=10),change)[0]
    assert climate==outcome
    monkeypatch.setattr(plan,'_levels',level_data)
    row = data.rows[data.codes[0]]
    # With a high at 10.6, the close is too high for a next-day retest.
    assert plan._evaluate(data,row,plan._rank(row)[1],climate,home._space)["status"]=="空间不足"
    data.data[-1,1,0]=10.9
    picked = plan._evaluate(data,row,plan._rank(row)[1],climate,home._space)
    assert picked['test']=='缩量收回'
    assert (picked['priority']==0)==(climate=='open')
    assert picked['zone'][0]<picked['level']<=picked['ceiling']<=picked['zone'][1]


@pytest.mark.parametrize('overrides',[
    {'name':' *ST示例'},{'name':''},{'name':'示例退'},{'volume':None},{'bars':60},
    {'net5':0},{'net':None},{'net':-2},{'ma20':11},{'refs':[]},
    {'refs':[dict(mode='平台突破',test='结构失守')]}])
def test_exclusions(data,overrides):
    assert plan._rank(dict(data.rows[data.codes[0]],**overrides)) is None


def test_prior_key_levels_only(data,monkeypatch):
    code = data.codes[0]
    def check(frame):
        assert len(frame)==60 and frame.trade_date.tolist()==data.days[-61:-1]
        assert frame.close.iloc[-1]==12
        return {'ok':True}
    monkeypatch.setattr(plan.study,'build_key_levels',check)
    assert plan._levels(data,code)['ok']


def test_wait_not_ready(data,monkeypatch):
    code=data.codes[0]
    row=data.rows[code]
    ref=plan._rank(row)[1]
    levels=level_data(data,code)
    monkeypatch.setattr(plan,'_levels',lambda *_:levels)
    def pick(**kw):
        return plan._evaluate(data,dict(row,**kw),ref,'open',home._space)
    assert pick(close=11.4)['status']=='等回踩'
    levels['resistance']=[]
    assert pick()['priority']>=4
    levels.update(level_data(data,code))
    levels['resistance'][0]['low']=10.51
    assert pick()['priority']>=4
    levels.update(level_data(data,code))
    for day,x in zip(data.flows,(6,1,1,-2,-2),strict=True):
        day[code]=x
    result=pick(net=6,net5=4)
    assert result['previous']==-2 and result['status']=='等资金持续' and result['positive']==3
    data.flows[-1][code]=math.nan
    with pytest.raises(ValueError):
        pick()


def test_no_duplicates_or_replacement_on_bad_data(data,monkeypatch):
    key=session(data)
    monkeypatch.setattr(plan,'_levels',level_data)
    plans=combine(data,key)
    assert [x['checked'] for x in plans]==[5,5]
    assert [x['stock']['code'] for x in plans]==data.codes[-2:][::-1]
    def broken(t,code):
        if code==t.codes[-1]:
            raise ValueError
        return level_data(t,code)
    monkeypatch.setattr(plan,'_levels',broken)
    assert combine(data,key)[0]['stock']['code']==data.codes[-2]
    for row in data.rows.values():
        row['net5']=None
    assert all('stock' not in b for b in combine(data,key))


def test_mismatch_and_expiry(data,monkeypatch):
    monkeypatch.setattr(plan,'_levels',level_data)
    key=session(data)
    with pytest.raises(ValueError):
        combine(data,'stale')
    data.prices[data.codes[0]]=(9,1,2)
    assert all(b['unavailable'] for b in combine(data,key))
    data.current=lambda:False
    with pytest.raises(ValueError):
        combine(data,key)
    data.current=lambda:True
    clock=plan._current.created
    monkeypatch.setattr(plan.time,'monotonic',lambda:clock+601)
    with pytest.raises(ValueError):
        combine(data,key)


def test_same_day_change_in_desk_inputs(data,tmp_path):
    path=tmp_path/'fake'
    path.write_bytes(b'one')
    key=session(data,{path:plan._version(path,99)})
    path.write_bytes(b'two!')
    with pytest.raises(ValueError):
        combine(data,key)
