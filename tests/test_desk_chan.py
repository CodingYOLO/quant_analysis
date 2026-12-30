"""Offline fixtures only. No production, user data, or network."""
from collections import Counter
from datetime import datetime
import math

import pytest

from app.strategy.desk_chan import (Leg, segments, patterns, timeline, minute_ends, ClosedBarMonitor,
                                    review_updates)
from mcp_server.p0_preview import SHANGHAI


def legs(points):
    return [Leg(i+1,i+2,a,b,i+2) for i,(a,b) in enumerate(zip(points,points[1:]))]


def detect(points, hist):
    return patterns(legs(points),list(range(1,len(points)+1)),hist)


def mirror(xs):
    return [60-x for x in xs]


@pytest.mark.parametrize("flip",[False,True])
def test_feature_gap_needs_second_sequence_and_time(flip):
    simple=[10,15,12,17,14,16,13]
    gap=[10,15,12,21,17,19,16,18,16.5,20]
    if flip:
        simple,gap=mirror(simple),mirror(gap)
    assert segments(legs(simple))==[Leg(1,4,simple[0],simple[3],7)]
    assert not segments(legs(gap[:-1]))
    # The same final feature also completes the reverse segment without
    # a gap. Both records must first appear at 10, neither at its extreme.
    assert segments(legs(gap))==[Leg(1,4,gap[0],gap[3],10,True),
                                 Leg(4,7,gap[3],gap[6],10,False)]


def test_extension_and_raw_boundary_retest():
    extended=UP[:5]+[29,16]+UP[5:]
    _,signals=detect(extended,[4.]*8+[1.]*6)
    assert [x.label for x in signals if "背驰" in x.label]==["盘整顶背驰"]
    assert not any(x.label=="一卖" for x in signals)
    z,s=detect(UP,HIST)
    lows,highs=UP.copy(),UP.copy()
    highs[-2]=38
    lows[6]=17
    rows=timeline(z,s,list(range(1,13)),lows,highs,UP,legs(UP))
    assert {(n.label,n.at) for n in rows if n.stage=="确认前已失效"}=={("二卖",12),("三买",7)}


UP=[10,20,12,18,15,35,26,31,28,38,32,36]
HIST=[4.]*6+[1.]*6


@pytest.mark.parametrize("flip",[False,True])
def test_center_and_all_classes_symmetric(flip):
    values=mirror(UP) if flip else UP
    hist=[-v for v in HIST] if flip else HIST
    zones,signals=detect(values,hist)
    assert len(zones)==2
    assert [(z.floor,z.ceiling) for z in zones]==([(42,48),(29,32)] if flip else [(12,18),(28,31)])
    labels=[s.label for s in signals]
    assert Counter(labels)==Counter(["三卖","底背驰","一买","三卖","二买"] if flip else
                                     ["三买","顶背驰","一卖","三买","二卖"])
    assert signals[-1].origin==10
    assert signals[0].guard==(42 if flip else 18)
    assert signals[-1].guard==values[-1]
    for i in range(2,len(values)+1):
        z,s=detect(values[:i],hist[:i])
        assert z==[x for x in zones if x.known<=i]
        assert s==[x for x in signals if x.known<=i]


def test_touching_boundary_and_failed_first_pullback():
    assert not detect([10,20,12,30,22],HIST[:5])[1]
    for retest in [17,18]:
        z,s=detect(UP[:6]+[retest],HIST[:7])
        assert len(z)==1 and not s
    assert not any(s.label=='二卖' for s in detect(UP[:-1]+[39],HIST)[1])
    assert not any(s.label=='一卖' for s in detect(UP,[1.]*12)[1])
    assert not any(s.label=='一卖' for s in detect(UP,[math.nan]*12)[1])
    assert not any(s.label=='一卖' for s in detect(UP[:9]+[50,32,36],HIST)[1])
    # Two overlapping outer ranges do not establish a trend.
    z,s=detect(UP[:6]+[19]+UP[7:],HIST)
    assert len(z)==2 and any(t.label=="盘整顶背驰" for t in s)
    assert not any(t.label in ("一卖","二卖") for t in s)


@pytest.mark.parametrize("flip",[False,True])
def test_momentum_watch_is_visible_before_lock_but_no_action(flip):
    series=mirror(UP[:10]) if flip else UP[:10]
    hist=[-v for v in HIST[:10]] if flip else HIST[:10]
    locked=legs(series[:-1])
    times=list(range(1,11))
    z,s=patterns(locked,times,hist)
    notes=timeline(z,s,times,series,series,series,locked,hist=hist)
    last=[n for n in notes if n.stage=="力度观察"]
    assert len(last)==1 and last[0].observed==10 and last[0].delay_bars==0
    assert last[0].label==("下探减速" if flip else "上冲减速")
    assert review_updates([("stroke",last[0])])==[]
    assert not any(t.label in ("一买","一卖") for t in s)


@pytest.mark.parametrize("flip",[False,True])
def test_review_needs_closed_recovery_not_wick_or_boundary_touch(flip):
    points = [10,20,12,18,22,20,21,22,24,18]
    series = mirror(points) if flip else points
    z,_=detect(series[:4],HIST[:4])
    times=list(range(1,len(series)+1))
    lows,highs=series.copy(),series.copy()
    if flip:
        lows[5]=39
        lows[6]=37
    else:
        highs[5]=21
        highs[6]=23
    notes=timeline(z,[],times,lows,highs,series,legs(series[:4]))
    alerts=review_updates([("stroke",n) for n in notes])
    assert [(n.stage,n.observed) for _,n in alerts]==[("回试转向",8),("回试失效",10)]
    assert alerts[0][1].at==6


def test_signals_observed_late_and_cancellation_survives_history():
    z,s=detect(UP,HIST)
    series=UP+[31,38,34]
    times=list(range(1,len(series)+1))
    notes=timeline(z,s,times,series,series,series,legs(UP))
    assert any(r.label=='一卖' and r.observed==14 and r.stage=='失效' for r in notes)
    assert any(r.label=='上离' and r.stage=='待回试' for r in notes)
    assert [n.label for _,n in review_updates([("stroke",n) for n in notes])
            if n.observed==10]==["一卖"]
    from dataclasses import replace
    old=next(r for r in s if r.label=="一卖")
    delayed=timeline(z,[replace(old,known=15)],times,series,series,series,legs(UP))
    records=[n for n in delayed if n.label=='一卖']
    assert len(records)==1 and records[0].stage=='确认前已失效' and records[0].delay_bars==5


@pytest.mark.parametrize('minutes',[1,5,15,30,60])
def test_lunch_and_auction_never_generate_fake_bars(minutes):
    times=minute_ends(['20260616'],minutes)
    assert len(times)==240//minutes
    hm=[datetime.fromtimestamp(t,SHANGHAI).strftime('%H:%M') for t in times]
    assert hm[len(hm)//2-1]=='11:30' and hm[-1]=='15:00'
    assert times[len(times)//2]-times[len(times)//2-1]==(90+minutes)*60


def sample(t,price=10):
    return dict(symbol="DEMO",minutes=1,adjustment="raw",source_kind="standard_ohlcv",
                source="fixture",basis_id="v1",
                closed=True,end=t,volume=10,open=price,close=price,high=price+.05,low=price-.05)


def monitor():
    return ClosedBarMonitor("DEMO",["20260616"],1,"raw",source="fixture",basis_id="v1")


def test_monitor_no_snapshots_duplicates_revisions_or_replays():
    m=monitor()
    a,b,c=m.state.ends[:3]
    for invalid in (dict(source_kind="snapshot"),dict(volume=0),dict(adjustment="qfq"),
                    dict(closed=False),dict(symbol="ANOTHER"),dict(minutes=5),
                    dict(source="other"),dict(basis_id="v2")):
        with pytest.raises(ValueError):
            m.advance(sample(a)|invalid,now=a)
    with pytest.raises(ValueError):
        m.advance(sample(a),now=a-1)
    assert m.advance(sample(a),now=a,warmup=True)==[]
    assert m.advance(sample(a),now=a)==[]
    assert m.advance(sample(b),now=b+30)==[]
    with pytest.raises(ValueError):
        m.advance(sample(b,11),now=b+30)
    with pytest.raises(ValueError):
        m.report()
    m=monitor()
    with pytest.raises(ValueError):
        m.advance(sample(c),now=c)


def test_stream_and_replay_are_consistent_and_emit_once():
    m=monitor()
    emitted=[]
    prices=[11,10,16,12,15,13,22,18,21,19,27,24,26,20,22,16,18,13,17]
    sequence=[a+(b-a)*i/7 for a,b in zip(prices,prices[1:]) for i in range(7)]
    for k,(t,v) in enumerate(zip(m.state.ends,sequence)):
        record=sample(t,v)
        new=m.advance(record,now=t)
        assert m.advance(record,now=t+2)==[]
        assert all(note.observed==t for _,note in new)
        emitted.extend(new)
    expected=[(scale,n) for scale,r in m.report().items() for n in r['notices']
              if n.stage!='确认前已失效']
    assert emitted and Counter(emitted)==Counter(expected)
    assert any(n.label=="三买" for _,n in emitted)
    for delayed in (True,False):
        shadow=monitor()
        for t,v in zip(shadow.state.ends,sequence):
            assert shadow.advance(sample(t,v),now=t+20 if delayed else t,warmup=not delayed)==[]
        assert shadow.report()==m.report()


def test_private_review_freshness_lunch_and_repeated_event_keys():
    m=monitor()
    prices=[11,10,16,12,15,13,22,18,21,19,27,24,26,20,22,16,18,13,17]
    sequence=[a+(b-a)*i/7 for a,b in zip(prices,prices[1:]) for i in range(7)]
    received=[]
    for t,v in zip(m.state.ends,sequence):
        record=sample(t,v)
        received.extend(m.review(record,now=t+1))
        assert m.review(record,now=t+2)==[]
    assert m.state.count>120
    assert received and len({r.event_key for r in received})==len(received)
    assert all(r.received==r.notice.observed+1 and r.basis==m.state.basis for r in received)
    assert not any(r.notice.stage in ("待回试","回试观察","确认前已失效") for r in received)
    n=monitor()
    t=n.state.ends[0]
    n.review(sample(t),now=t+120,warmup=True)
    with pytest.raises(ValueError):
        n.review(sample(t+60),now=t+61)


def test_index_requires_own_basis_and_closed_days():
    import pandas as pd
    from app.strategy.desk_structure import index_replay
    days=["20260615","20260616"]
    rows=pd.DataFrame(dict(ts_code="INDEX",trade_date=days,open=10,low=9,high=11,close=10,vol=1))
    now=datetime(2026,6,16,15,tzinfo=SHANGHAI)
    state=index_replay(rows,days,"INDEX",as_of=now)
    assert state.basis==("INDEX","daily","index_points")
    for data,at in ((rows.assign(ts_code="OTHER"),now),(rows.iloc[:-1],now),
                    (rows.assign(vol=0),now),(rows,now.replace(hour=14))):
        with pytest.raises(ValueError):
            index_replay(data,days,"INDEX",as_of=at)
