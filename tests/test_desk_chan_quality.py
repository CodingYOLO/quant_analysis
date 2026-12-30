"""Offline rule fixtures. No quotes, files, providers, subscriptions or notifications."""
from collections import Counter
from dataclasses import replace

import pytest

from app.strategy.desk_chan import analyze, minute_ends, review_updates
from app.strategy.desk_chan_quality import (
    ObservationBook, WatchMonitor, _volume_ratio, evidence, replay,
)
from app.strategy.desk_structure import Structure
from scripts.check_desk_chan import _quality


DAYS = ["20260608", "20260609", "20260610", "20260611", "20260612", "20260615"]
POINTS = [11,10,16,12,15,13,22,18,21,19,27,24,26,20,22,16,18,13,17]
PATH = [a+(b-a)*k/7 for a,b in zip(POINTS, POINTS[1:]) for k in range(7)]


def minute():
    return WatchMonitor("UNIT", [DAYS[-1]], 1, "raw", source="fixture", basis_id="v1")


def bar(t, price):
    return dict(symbol="UNIT", minutes=1, adjustment="raw", source_kind="standard_ohlcv",
                source="fixture", basis_id="v1", closed=True, end=t, volume=200, volume_kind="bar",
                open=price, close=price, high=price+.05, low=price-.05)


def push(s, price, volume=100, basis="a", lo=None, hi=None):
    t = s.ends[s.count]
    s.feed(t, as_of=t, basis=s.basis, open_=price, close=price,
           high=price+.05 if hi is None else hi, low=price-.05 if lo is None else lo,
           volume=volume, volume_basis=basis)


def daily(n):
    return Structure([1700000000+i*86400 for i in range(n)], ("TEST","daily","qfq","fixed"))


@pytest.mark.parametrize("flip", [False, True])
def test_provisional_time_and_original_lock_remain_independent(flip):
    m = minute()
    history, alerts = [], []
    for t, x in zip(m.source.state.ends, PATH):
        b = bar(t, 60-x if flip else x)
        now = m.advance(b, now=t+2)
        assert all(event.observed == t for event in now)
        alerts.extend(now)
        history.extend(m.last_changes)
        assert m.advance(b, now=t+3)==[] and not m.last_changes
    assert all(n.received == n.observed+2 for n in history)
    assert [replace(n,received=None) for n in history] == replay(m.source.state)
    early = [n for n in history if n.state == "形成中"]
    locks = [n for n in history if n.state == "已锁定"]
    assert {n.label for n in early} == ({"三卖","一买","二买"} if flip else {"三买","一卖","二卖"})
    assert all(n.visible-n.at == 120 and "待确认" in n.title for n in early)
    assert all(n.observed-n.visible == 420 for n in locks)
    assert all(n.state != "形成中" for n in alerts)  # no comparable five-day slot
    assert all(n.quality.pivot_volume_ratio is None for n in locks)
    assert len([n for n in alerts if n.state=="已锁定"]) == len(locks)
    reviewed = analyze(m.source.state)["stroke"]["notices"]
    confirmed = review_updates(("stroke", n) for n in reviewed)
    assert [(n.label,n.at,n.observed) for n in locks] == [
        (n.label,n.at,n.observed) for _,n in confirmed if n.stage=="结构候选"]


@pytest.mark.parametrize("sell", [False, True])
def test_comparable_volumes_signed_efficiency_and_no_future_data(sell):
    s = daily(90)
    prices = [11.0]*60+[11.3,11.1,10.9,10.7,10.95,11.2]
    for i, p in enumerate(prices):
        push(s, 22-p if sell else p, 40 if i==63 else 130 if i==65 else 100)
    q = evidence(s,s.ends[63],s.ends[65],-1 if sell else 1)
    assert q.pivot_volume_ratio==.4
    assert q.current_volume_ratio==pytest.approx(130/88)
    assert (q.approach_er,q.departure_er)==((1.,-1.) if sell else (-1.,1.))
    assert q.crossed_pivot_bar and q.price_shift==("上行转弱" if sell else "下行转强")
    assert q.prior_band is not None and q.prior_band.as_of == s.ends[62]
    assert (q.pullback_score is None)==sell
    for value in [7,20,3,19]:
        push(s,value,volume=8000)
    assert evidence(s,s.ends[63],s.ends[65],-1 if sell else 1)==q


def test_prior_touch_pierce_reclaim_and_loss_do_not_mix():
    s = daily(80)
    for value in [10.]*60+[10.2,10.16,10.12]:
        push(s,value)
    push(s,10.06,40,lo=9.7)
    push(s,10.2)
    push(s,10.4,130)
    q = evidence(s,s.ends[63],s.ends[65],1)
    assert q.prior_band.pierced and q.prior_band.held and not q.prior_band.closed_through
    assert "下穿支撑后收回" in q.strengths
    assert q.assessment=="缩量后转向获量能支持"
    push(s,9.5)
    push(s,10.5)
    late = evidence(s,s.ends[63],s.ends[67],1)
    assert late.prior_band.held and late.prior_band.closed_through
    assert "观察前曾收盘穿越事前价带" in late.conflicts
    assert late.assessment=="存在反证"


def test_no_fake_volume_and_no_efficiency_across_breaks():
    s = daily(10)
    for i in range(10):
        push(s,10,100,basis="b" if i>=5 else "a")
    result = evidence(s,s.ends[6],s.ends[9],1)
    assert result.pivot_volume_ratio is result.current_volume_ratio is None
    assert result.departure_er is result.approach_er is None
    assert result.pullback_score is None
    s = Structure(minute_ends(DAYS, 30),("UNIT",30,"raw","fixture","r"))
    for k in range(48):
        push(s,10+k/100, 80 if k==43 else 100 if k%8==3 else 500)
    assert _volume_ratio(s,35) is None
    assert _volume_ratio(s,43)==pytest.approx(.8)
    assert evidence(s,s.ends[43],s.ends[45],1).departure_er is None
    assert evidence(s,s.ends[44],s.ends[46],1).departure_er==1


def test_silent_start_suppresses_unseen_expiry_and_duplicate():
    m = minute()
    visible = []
    for i,(t,p) in enumerate(zip(m.source.state.ends,PATH)):
        visible.extend((i,n.label,n.state) for n in m.advance(bar(t,p), now=t+20 if i<90 else t))
        if i == 90:
            assert m.last_changes[0].state=="失效" and not visible
    # A later, independently locked second sell is still a new, timely event.
    assert visible == [(93,"二卖","已锁定")]
    m=minute()
    for i,(t,p) in enumerate(zip(m.source.state.ends,PATH)):
        notices=m.advance(bar(t,p), now=t, warmup=i<58)
        if i<58:
            assert not notices and not m.last_changes
        elif i==58:
            assert [n.state for n in notices]==["已锁定"]
            assert m.advance(bar(t,p),now=t+1)==[]
            break


def test_early_endpoint_revised_without_erasing_original_record():
    m = minute()
    events=[]
    seq = PATH[:52]+[19,18,17,18,19,20,21,22,23,22,21,20,19,18,17]
    for t,p in zip(m.source.state.ends,seq):
        m.advance(bar(t,p), now=t)
        events.extend(m.last_changes)
    assert events[0].state=="形成中"
    end = [e for e in events if e.key == events[0].key][1]
    assert end.state=="已替换" and end.observed>events[0].observed
    assert end.quality is None
    assert [replace(n,received=None) for n in events]==replay(m.source.state)
    assert end.key!=next(e.key for e in events if e.state=="形成中" and e.key!=end.key)


def test_quality_grade_no_followup_censored_as_zero():
    m = minute()
    for i,(t,p) in enumerate(zip(m.source.state.ends,PATH[:52])):
        m.advance(bar(t,p), now=t)
    counts = Counter()
    events = replay(m.source.state)
    _quality(events,m.source.state,counts,{},dict(visible=[],lead=[]))
    assert counts["末端待定"]==counts["形成中_缺后续三根"]==1
    assert counts["形成中_可观察三根"]==0
    with pytest.raises(AssertionError):
        _quality(events+events,m.source.state,Counter(),{},dict(visible=[],lead=[]))
    with pytest.raises(ValueError):
        ObservationBook(m.source.state)
    with pytest.raises(ValueError):
        m.book.on_bar()


@pytest.mark.parametrize("flip", [False,True])
@pytest.mark.parametrize("previews", [False,True])
def test_same_slot_preview_and_replacement_are_separate_and_not_replayed(flip,previews):
    settings = {"include_previews":True} if previews else {}
    m=WatchMonitor("UNIT", DAYS, 1, "raw", source="fixture", basis_id="v1", **settings)
    grid=m.source.state.ends
    for kind in ("counter", None):
        with pytest.raises(ValueError):
            m.advance(bar(grid[0],10)|dict(volume_kind=kind), now=grid[0])
    seq = PATH[:52]+[19,18,17,18,19,20]
    if flip:
        seq = [60-p for p in seq]
    for t in grid[:-240]:
        assert not m.advance(bar(t,seq[0]), now=grid[-241], warmup=True)
    sent, history=[], []
    for i,(t,p) in enumerate(zip(grid[-240:],seq)):
        row = bar(t,p) | dict(volume=80 if i==49 else 200)
        sent.extend(m.advance(row, now=t+2))
        history.extend(m.last_changes)
        assert m.advance(row,now=t+3)==[]
    first=history[0]
    assert first.state=="形成中" and first.priority=="重点观察"
    assert first.label==("三卖" if flip else "三买")
    assert first.quality.current_volume_ratio==1
    assert first.quality.pivot_volume_ratio==.4
    assert first.quality.prior_band is None
    assert history[1].key==first.key and history[1].state=="已替换"
    assert sent==(history[:2] if previews else [])


def test_companion_samples_are_disjoint(monkeypatch):
    import pandas as pd
    import scripts.check_desk_chan as check
    day="20260615"
    universe = [f"{n:06}.SZ" for n in range(521)]
    def table(names):
        return pd.DataFrame({"ts_code":names,"trade_date":day})
    monkeypatch.setattr(check,"_read",lambda *a: table(universe))
    monkeypatch.setattr(check,"_partitions",lambda g,ds,names,f: table(names))
    panels = [{name for name,_,_ in check._stocks([day],100,p)} for p in range(5)]
    assert panels[0] == {universe[i*521//100] for i in range(100)}
    assert len(set.union(*panels)) == 500
    with pytest.raises(ValueError):
        list(check._stocks([day],100,5))
