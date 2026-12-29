"""Isolated control-path tests only. They cannot certify a real trading session."""
from datetime import datetime, timedelta
from types import SimpleNamespace
import json

import pytest

from scripts import check_mcp_l1_units as audit
from scripts import check_mcp_continuity as qa
from scripts import prepare_mcp_quality as package

MATCH = 'volume_x1_counter_x100'


def exercise(slot='am', *, start=None, issue=None, match=MATCH):
    stamp = start or ('10:55' if slot=='am' else '13:01')
    base = datetime.fromisoformat('2026-12-30T'+stamp).replace(tzinfo=audit.TZ)
    virtual = SimpleNamespace(seconds=0, reads=0)
    def now():
        return base+timedelta(seconds=virtual.seconds)
    def sleep(dt):
        virtual.seconds += dt + (12 if issue=='oversleep' else 0)
    def fetch(path):
        virtual.reads += 1
        i = (virtual.reads-1)//2
        if issue=='deny' and i==2:
            raise RuntimeError('NEVER_LOG_THIS '+path)
        clock = now()
        t = clock.timestamp()-2
        if issue=='am_carry':
            t = base.replace(hour=11,minute=29).timestamp()
        if issue=='backwards' and i==2:
            t -= 40
        n = 0 if issue=='idle' else i
        q = dict(ts_code=audit.SYMBOL, ts=t, price=10., low=9., high=11.,
                 prev_close=10., pct_chg=0, amount=1e8+n*100000, vol=1e7+n*10000,
                 inner=49000+n*40, outer=51000+n*60)
        if i==3 and issue=='scale':
            q["inner"] *= 100
            q["outer"] *= 100
        if i==2 and issue=='reset':
            q.update(amount=1e8,vol=1e7,inner=49000,outer=51000)
        if '/raw?' in path:
            return dict(ok=True,data={audit.SYMBOL:q})
        assert '/quotes?' in path
        if issue=='tick':
            q['ts'] -= 1
        phase = 'continuous_am' if issue=='phase' else qa.SLOTS[slot][2]
        return dict(data_kind='REAL',source='Web L1; merged fallback excluded',live=True,
                    trade_date=clock.date().isoformat(),
                    rows=[dict(available=issue!='external',symbol=audit.SYMBOL,quote=q)],
                    status=dict(source='全推',data_kind='REAL',trade_day_confirmed=True,
                                market_state=phase,clock_phase=phase,feed_running=True,
                                freshness='live',fullpush_updated_at_utc=clock.isoformat()))
    result=qa.run(audit,slot,match,lambda *_:(issue!='holiday',None),
                  now,fetch,lambda:virtual.seconds,sleep)
    assert not result['approved_for_analysis']
    assert not any(x in json.dumps(result) for x in (audit.SYMBOL,'NEVER_LOG_THIS','pct_chg','outer'))
    return result,virtual.reads


@pytest.mark.parametrize('slot,expected,count',[('am',[5,15,30],61),('pm',[5],11)])
def test_windows_are_independent_and_bounded(slot,expected,count):
    r,n=exercise(slot)
    assert r['windows']==expected and 'stopped' not in r
    assert r['checked_steps']==r['active_steps']==count-1 and n==count*2


@pytest.mark.parametrize('params,count',[
    (dict(start='10:54'),0),(dict(start='10:58'),0),(dict(start='12:30'),0),
    (dict(issue='holiday'),0),(dict(match='unknown'),0),
    (dict(issue='deny'),5),(dict(issue='scale'),8),(dict(issue='reset'),6),
    (dict(issue='tick'),2),(dict(issue='idle'),22),(dict(issue='backwards'),6),
    (dict(issue='oversleep'),2),(dict(issue='external'),2),
    (dict(slot='pm',issue='am_carry'),2),(dict(slot='pm',issue='phase'),2)])
def test_cannot_replay_or_bridge_breaks(params,count):
    r,n=exercise(**params)
    assert 'stopped' in r and not r['windows'] and n==count


def test_stream_requires_fixed_arguments_and_does_not_replay_spot(monkeypatch):
    import http.client
    from mcp_server import v34_window, factor_screen_preview
    import mcp_server
    import sys
    monkeypatch.setattr(mcp_server,'v34_window',v34_window)
    monkeypatch.setitem(sys.modules,'mcp_server.v34_window',v34_window)
    monkeypatch.setattr(factor_screen_preview,'cached_session',lambda *_:(False,None))
    seen=[]
    monkeypatch.setattr(http.client,'HTTPConnection',lambda *x,**kw:seen.append(1))
    for bad in ('','x','am;','am\n'):
        with pytest.raises(ValueError):
            package.continuity_source(bad,MATCH)
        with pytest.raises(ValueError):
            package.continuity_source('am',bad)
    ns={}
    exec(compile(package.continuity_source('pm',MATCH),'<off-session>','exec'),ns)
    assert ns['audit'].__name__!='__main__' and not seen
