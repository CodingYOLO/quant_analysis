from datetime import datetime

import pandas as pd
import pytest

from app.strategy.desk_structure import Structure, daily_replay
from mcp_server.p0_preview import SHANGHAI

SERIES=[10, 9, 10, 11, 12, 13, 12, 11, 10, 9, 10, 11, 12, 13, 14, 13, 12, 11, 10, 9, 10, 11]


def bars(xs):
    state=Structure(range(1,len(xs)+1),"common")
    for t,x in enumerate(xs,1):
        state.feed(t,as_of=t,basis="common",high=x+.5,low=x-.5,open_=x,close=x)
    return state


def test_structure_cannot_be_backdated():
    result=bars(SERIES)
    assert [(p.side,p.at,p.known) for p in result.fractals[:2]]==[("bottom",2,4),("top",6,8)]
    assert [(a.at,b.at,k) for a,b,k in result.strokes]==[(2,6,12),(6,10,17),(10,15,22)]
    for i in range(1,len(SERIES)+1):
        prefix=bars(SERIES[:i])
        assert prefix.fractals==[p for p in result.fractals if p.known<=i]
        assert prefix.strokes==[s for s in result.strokes if s[2]<=i]
    assert not bars([9,10]*8).strokes


def test_inclusion_replaces_open_range_only():
    state=Structure(range(1,7),"common")
    for i,(lo,hi) in enumerate([(8,10),(9,12),(10,11),(8,12.5),(7,9),(6,10)],1):
        state.feed(i,as_of=i,basis="common",high=hi,low=lo,open_=lo,close=hi)
    assert [(b.high,b.low) for b in state.ranges]==[(10,8),(12.5,10),(9,6)]
    assert not state.fractals


def test_missing_future_changed_basis_and_malformed_bar_rejected():
    state=Structure([1,2,3],"common")
    for bad in ({"end":2},{"as_of":0},{"basis":"mixed"},{"high":8},{"low":float("nan")}):
        with pytest.raises(ValueError):
            state.feed(**dict(dict(end=1,as_of=1,basis="common",high=11,low=9,open_=10,close=10),**bad))
    assert state.count==0


def test_daily_wrapper_requires_date_alignment_and_full_adjustment():
    days=['20260615','20260616','20260617','20260618']
    d=pd.DataFrame(dict(ts_code='SAMPLE',trade_date=days,open=[10,9,10,11],close=[10,9,10,11],vol=20))
    d['high']=d.close+.5
    d['low']=d.close-.5
    f=d[['trade_date','ts_code']].assign(adj_factor=1.)
    now=datetime(2026,6,18,15,tzinfo=SHANGHAI)
    assert len(daily_replay(d,f,days,as_of=now).fractals)==1
    for a,b,at in ((d,f.iloc[:-1],now),(d.iloc[1:],f,now),(d,f,now.replace(hour=14)),
                   (d,f.assign(ts_code='OTHER'),now),(d.assign(vol=0),f,now)):
        with pytest.raises(ValueError):
            daily_replay(a,b,days,as_of=at)
