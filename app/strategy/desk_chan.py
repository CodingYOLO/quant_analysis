"""Offline Chan-style structure research on completed, aligned bars.

The stroke and segment resolutions are separate finite-level approximations.
Nothing here subscribes, enables live signals, sends messages or places orders.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, fsum

from app.strategy.desk_structure import Range, Structure


@dataclass(frozen=True)
class Leg:
    start: int
    end: int
    a: float
    b: float
    known: int
    gap: bool = False

    @property
    def up(self):
        return self.b > self.a

    @property
    def low(self):
        return min(self.a, self.b)

    @property
    def high(self):
        return max(self.a, self.b)


def _check_chain(legs):
    prev = None
    for leg in legs:
        if not (0 < leg.start < leg.end <= leg.known and leg.a != leg.b
                and isfinite(leg.a) and isfinite(leg.b) and leg.low > 0):
            raise ValueError("invalid confirmed leg")
        if prev and (prev.end != leg.start or prev.b != leg.a or prev.up == leg.up
                     or prev.known > leg.known):
            raise ValueError("legs must alternate, connect and arrive in order")
        prev = leg


def _overlap(legs):
    return max(r.low for r in legs), min(r.high for r in legs)


def _turns(legs, start):
    """Opposite strokes form the feature sequence. Keep source indices through inclusion."""
    up = legs[start].up
    features = []
    for index in range(start + 1, len(legs), 2):
        x = legs[index]
        cur = Range(x.high, x.low, index, index)
        if features and (cur.high-features[-1].high)*(cur.low-features[-1].low) <= 0:
            rising = features[-1].high > features[-2].high if len(features)>1 else up
            features[-1] = features[-1].absorb(cur, rising)
            continue
        features.append(cur)
        if len(features) < 3:
            continue
        a, b, c = features[-3:]
        if up and b.high > max(a.high,c.high) and b.low > max(a.low,c.low):
            yield b.high_time, index, a.high < b.low
        if not up and b.low < min(a.low,c.low) and b.high < min(a.high,c.high):
            yield b.low_time, index, a.low > b.high


def _next_segment(legs, start):
    """Use the earliest knowable endpoint. An unclosed gap cannot backdate a turn."""
    if len(legs)-start < 6:
        return None
    low, high = _overlap(legs[start:start+3])
    if low >= high:
        return None
    first = legs[start]
    best = None
    for tip, seen, gap in _turns(legs, start):
        if best and seen >= best[0]:
            break
        if tip < start+3:
            continue
        if gap:
            # A reversal fractal must occur on the reverse feature sequence.
            # Its own gap does not require another recursive confirmation.
            reverse = next(_turns(legs,tip), None)
            if reverse is None:
                continue
            seen = max(seen,reverse[1])
        edge = legs[tip]
        block = legs[start:tip]
        if first.up:
            good = (first.a == min(x.low for x in block) and
                    edge.a == max(x.high for x in legs[start:seen+1]))
        else:
            good = (first.a == max(x.high for x in block) and
                    edge.a == min(x.low for x in legs[start:seen+1]))
        if good and (best is None or seen < best[0]):
            best = seen, tip, gap
    return best


def segments(strokes):
    """Separate ambiguous starting fragments. Never bridge two non-adjacent legs."""
    _check_chain(strokes)
    result = []
    start = 0
    while start+5 < len(strokes):
        # Before the first segment a later start can qualify first. Only consider
        # starts with a completed three-stroke overlap before the best known time.
        found = _next_segment(strokes,start)
        if not result:
            probe = start+1
            while probe+5 < (found[0] if found else len(strokes)):
                other = _next_segment(strokes,probe)
                if other and (not found or other[0] < found[0]):
                    start,found=probe,other
                probe += 1
        if not found:
            break
        seen, tip, gap = found
        known = max(strokes[seen].known, result[-1].known if result else 0)
        result.append(Leg(strokes[start].start,strokes[tip].start,
                          strokes[start].a,strokes[tip].a,known,gap))
        start = tip
    _check_chain(result)
    return result


@dataclass(frozen=True)
class Zone:
    first: int
    floor: float
    ceiling: float
    low: float
    high: float
    known: int


@dataclass(frozen=True)
class Setup:
    label: str
    side: int       # +1 upward hypothesis, -1 downward hypothesis
    at: int         # actual extremum, never the alert time
    known: int
    guard: float
    zone: Zone
    evidence: tuple
    origin: int | None = None
    prerequisite: float | None = None


def _weakening(earlier, later, hist, positions):
    """Both lower absolute speed and lower same-side MACD area are required."""
    def force(leg):
        start,end = positions[leg.start],positions[leg.end]
        values = hist[start+1:end+1]
        if not values or not all(isfinite(v) for v in values):
            return None
        area = fsum(max(0.0, v if leg.up else -v) for v in values)
        if area <= 0:
            return None
        return abs(leg.b-leg.a)/(end-start),area
    a,c = force(earlier),force(later)
    if not a or not c or c[0]>=a[0] or c[1]>=a[1]:
        return None
    return (("进入速度",a[0]),("离开速度",c[0]),("进入柱面积",a[1]),("离开柱面积",c[1]))


def patterns(legs, ends, hist):
    """Conservative fixed-core centers, extended until a strict first retest clear of the core."""
    _check_chain(legs)
    positions = {t:i for i,t in enumerate(ends)}
    if (len(ends)!=len(hist) or sorted(positions)!=list(ends)
            or any(t not in positions for r in legs for t in (r.start,r.end,r.known))):
        raise ValueError("indicator and structure grids must be identical")
    zones, signals = [], []
    begin, current, prior_range = 0, None, None
    second = {}
    for i,leg in enumerate(legs):
        if i in second:
            prior = second.pop(i)
            side = prior.side
            if (leg.up == (side<0) and (leg.b-prior.guard)*side>0
                    and (legs[i-1].b-prior.guard)*side>0):
                signals.append(Setup("二买" if side>0 else "二卖",side,leg.end,leg.known,
                                     leg.b,prior.zone,(("首次回试",leg.b),("第一类极值",prior.guard)),
                                     prior.at, prior.guard))
        if current is None:
            if i < begin+2:
                continue
            triple = legs[i-2:i+1]
            lo,hi = _overlap(triple)
            if lo >= hi:
                continue
            current = Zone(i-2,lo,hi,min(x.low for x in triple),max(x.high for x in triple),leg.known)
            zones.append(current)
            continue
        z = current
        last = legs[i-1]
        if leg.low > z.ceiling or leg.high < z.floor:
            # The previous move started inside or crossed the core. Require an actual
            # retracement, not the departure itself, a boundary touch or a late bounce.
            above = leg.low > z.ceiling
            bound = z.ceiling if above else z.floor
            # The three legs establishing a center cannot double as its departure.
            if (i >= z.first+4 and last.up == above and leg.up != above
                    and last.low<=bound<=last.high):
                signals.append(Setup("三买" if above else "三卖",1 if above else -1,leg.end,
                                     leg.known,bound,z,(("离开极值",last.b),("首次回试",leg.b),
                                                        ("中枢边界",bound)),last.end,bound))
            # The old center's extensions count, but not its departure. Store the
            # range privately so future extensions cannot rewrite a published zone.
            previous = legs[z.first:max(z.first+3,i-1)]
            prior_range = min(x.low for x in previous), max(x.high for x in previous)
            current,begin = None,i
            continue
        if z.first == 0:
            continue  # left-censored entry
        entry = legs[z.first-1]
        if leg.up != entry.up:
            continue
        # Require a fresh extreme against the entire extension, not a smaller oscillation.
        prev = legs[z.first-1:i]
        new_extreme = leg.b > max(x.high for x in prev) if leg.up else leg.b < min(x.low for x in prev)
        if not new_extreme:
            continue
        evidence = _weakening(entry,leg,hist,positions)
        if not evidence:
            continue
        inside = legs[z.first:i]
        trend = prior_range is not None and (
            prior_range[1] < min(r.low for r in inside) if leg.up
            else prior_range[0] > max(r.high for r in inside)
        )
        side = -1 if leg.up else 1
        form = "顶" if leg.up else "底"
        label = form+"背驰" if trend else "盘整"+form+"背驰"
        signals.append(Setup(label,side,leg.end,leg.known,leg.b,z,evidence))
        if trend:
            one = Setup("一卖" if leg.up else "一买",side,leg.end,leg.known,leg.b,z,evidence)
            signals.append(one)
            second[i+2]=one
    return zones,signals


@dataclass(frozen=True)
class Notice:
    label: str
    stage: str
    side: int
    at: int
    observed: int
    guard: float
    zone_at: int
    reason: str
    delay_bars: int


def _watch_momentum(z, legs, index, ends, lows, highs, closes, hist, cut, note):
    """First *current* extreme with weaker thrust per open leg, never an early 1-B/S."""
    if not z.first:
        return
    entry = legs[z.first-1]
    side = -1 if entry.up else 1
    label = "上冲减速" if entry.up else "下探减速"
    prices = highs if entry.up else lows
    outer = max if entry.up else min
    boundary = z.ceiling if entry.up else z.floor
    for j in range(z.first+2, len(legs)):
        previous = legs[j]
        start = index[previous.known]
        if start >= cut:
            break
        if previous.up == entry.up:
            continue
        stop = min(cut,index[legs[j+1].known]) if j+1<len(legs) else cut
        if stop<=start:
            continue
        peak = outer(prices[index[entry.start]:start])
        for k in range(start,stop):
            latest = outer(peak,prices[k])
            if latest == peak:
                continue
            peak = latest
            if (closes[k]-boundary)*side >= 0 or ends[k] <= previous.end:
                continue
            partial = Leg(previous.end,ends[k],previous.b,peak,ends[k])
            if partial.up==entry.up and _weakening(entry,partial,hist,index):
                note(label,"力度观察",side,ends[k],ends[k],peak,z,
                     "当前创新极值，速度与同向柱面积较小，未锁定且非背驰确认")
                break


def timeline(zones, signals, ends, lows, highs, closes, legs, *, hist=None):
    """Emit observations causally. Same-bar contact counts as a failed strict retest."""
    index = {t:i for i,t in enumerate(ends)}
    if (not len(lows)==len(highs)==len(closes)==len(ends)
            or sorted(index)!=list(ends) or not all(
                0 < lo <= c <= hi and isfinite(hi) for lo,c,hi in zip(lows,closes,highs))):
        raise ValueError("bar and event grids must match")
    out = []
    def note(label,stage,side,at,observed,guard,z,reason):
        out.append(Notice(label,stage,side,at,observed,guard,z.known,reason,
                          index[observed]-index[at]))
    # Price-only early watches live from center discovery, never from original extremum.
    for z in zones:
        j = index[z.known]
        first_out = next((r for r in legs[z.first+3:] if r.low>z.ceiling or r.high<z.floor),None)
        cut = index[first_out.known] if first_out else len(ends)
        if hist is not None:
            if len(hist)!=len(ends):
                raise ValueError("incorrect indicator grid")
            _watch_momentum(z,legs,index,ends,lows,highs,closes,hist,cut,note)
        side = 0
        retest = None
        turned = False
        for i in range(j,cut):
            if side==0:
                side=1 if closes[i]>z.ceiling else -1 if closes[i]<z.floor else 0
                if side:
                    bound=z.ceiling if side==1 else z.floor
                    label="上离" if side==1 else "下离"
                    start=ends[i]
                    note(label,"待回试",side,start,start,bound,z,"收盘越界，尚无完整回试")
                continue
            if (lows[i]<=bound if side>0 else highs[i]>=bound):
                note(label,"回试失效" if turned else "撤销",side,start,ends[i],bound,z,
                     "触及或重新进入中枢")
                side=0
                retest=None
                turned=False
            elif not turned and side*(closes[i]-closes[i-1])<0:
                if retest is None:
                    note(label,"回试观察",side,start,ends[i],bound,z,"仍在中枢外，不能认定第三类点")
                retest=i
            elif not turned and retest is not None:
                # Price-only heads-up, observable before the next stroke is locked.
                # Require a close beyond the last counter-direction bar, no wick alone.
                reference = highs[retest] if side>0 else lows[retest]
                if (closes[i]-reference)*side > 0:
                    turned=True
                    note(label,"回试转向",side,ends[retest],ends[i],bound,z,
                         "回试未触中枢，收盘越过最近反向K线，仍待结构确认")
        if side and cut<len(ends):
            note(label,"观察结束",side,start,ends[cut],bound,z,"结构已更新，另看新确认记录")

    for s in signals:
        a,b=index[s.at],index[s.known]
        if s.origin is not None:
            # A wick inside the raw pullback can break the premise even when
            # normalized pivots seem to clear the first extreme or zone.
            if any((lows[k]<=s.prerequisite if s.side>0 else highs[k]>=s.prerequisite)
                   for k in range(index[s.origin]+1,a+1)):
                note(s.label,"确认前已失效",s.side,s.at,s.known,s.guard,s.zone,
                     "回试途中已破坏前提")
                continue
        # If the evidence level was already breached while waiting for confirmation,
        # keep the record for replay but never show a fresh actionable alert.
        hit = next((k for k in range(a+1,len(ends))
                    if (lows[k]<=s.guard if s.side>0 else highs[k]>=s.guard)),None)
        if hit is not None and hit<=b:
            note(s.label,"确认前已失效",s.side,s.at,s.known,s.guard,s.zone,"等待期间已触及失效位")
            continue
        note(s.label,"结构候选",s.side,s.at,s.known,s.guard,s.zone,
             "仅提示结构证据，不构成操作指令")
        if hit is not None:
            note(s.label,"失效",s.side,s.at,ends[hit],s.guard,s.zone,"触及或越过参考边界")
    return sorted(out,key=lambda x:x.observed)


def review_updates(events):
    """Select personal review events. Raw observations remain available on the timeline."""
    selected = {}
    for level, event in events:
        if event.stage not in ("回试转向","回试失效","结构候选","失效"):
            continue
        # A trend divergence and the associated first-class point are one
        # observation. Do not count their shared evidence twice.
        key = (level,event.zone_at,event.observed,event.stage,event.side,event.at,event.guard)
        if key not in selected or event.label in ("一买","一卖"):
            selected[key] = (level,event)
    return list(selected.values())


def analyze(state):
    """Inspect a completed prefix using only its own closed prices and locked strokes."""
    import pandas as pd
    from app.factors.core import macd
    closes, lows, highs = state.closes, state.lows, state.highs
    times = state.ends[:state.count]
    if not times or len(times)!=len(closes) or len(lows)!=len(times) or len(highs)!=len(times):
        raise ValueError("no complete grid")
    hist = macd(pd.Series(closes,dtype=float))["hist"].tolist()
    strokes = [Leg(a.at,b.at,a.price,b.price,t) for a,b,t in state.strokes]
    result = {}
    for label,legs in (("stroke",strokes),("segment",segments(strokes))):
        zones, signals = patterns(legs,times,hist)
        result[label]=dict(legs=legs,zones=zones,signals=signals,
                           notices=timeline(zones,signals,times,lows,highs,closes,legs,hist=hist))
    return result


def daily_study(raw, factors, days, *, as_of):
    from app.strategy.desk_structure import daily_replay
    state=daily_replay(raw,factors,days,as_of=as_of)
    return analyze(state)


def minute_ends(open_days, minutes):
    """Trusted exchange calendar days only. Right-edge stamps. Do not span lunch."""
    from datetime import datetime, timedelta
    from mcp_server.p0_preview import SHANGHAI
    dates=list(open_days)
    if (type(minutes) is not int or minutes not in (1,5,15,30,60) or not dates
            or dates!=sorted(set(dates)) or len(dates)*(240//minutes)>7200):
        raise ValueError("invalid calendar or interval")
    ends=[]
    for d in dates:
        if not isinstance(d,str) or len(d)!=8 or not d.isascii() or not d.isdigit():
            raise ValueError("invalid session")
        day=datetime.strptime(d,"%Y%m%d").replace(tzinfo=SHANGHAI)
        if day.weekday()>=5:
            raise ValueError("invalid session")
        for h,m in ((9,30),(13,0)):
            start=day.replace(hour=h,minute=m)
            ends.extend(int((start+timedelta(minutes=n)).timestamp()) for n in range(minutes,121,minutes))
    return ends


@dataclass(frozen=True)
class Review:
    basis: tuple
    level: str
    received: int
    notice: Notice

    @property
    def event_key(self):
        """Stable for the same instrument, interval, source, price regime and observation."""
        n = self.notice
        return (self.basis,self.level,n.zone_at,n.at,n.observed,n.stage,n.label,n.side)


class ClosedBarMonitor:
    """In-process research only. No I/O. Start silent, then accept one new closed bar at a time.

    Supply an established trading calendar and one fixed symbol, adjustment
    and source. A missing bar must be reconciled by a new silent warm-up.
    """
    def __init__(self,symbol,days,minutes,adjustment,*,source,basis_id):
        # basis_id identifies the adjustment anchor or the uninterrupted
        # raw-price regime. A corporate action requires a fresh warm-up.
        if (not all(isinstance(x,str) and x.strip() for x in (symbol,source,basis_id))
                or adjustment not in ("raw","qfq")):
            raise ValueError("invalid series")
        self.minutes=minutes
        self.state=Structure(minute_ends(days,minutes),(symbol,minutes,adjustment,source,basis_id))
        self.last_end=0
        self.broken=False
        self.previous=None
        self.last_report=None
        self.last_clock=0

    def review(self, bar, *, now, warmup=False):
        """Consume one bar instead of advance() when only the review queue is needed."""
        events = self.advance(bar, now=now, warmup=warmup)
        return [Review(self.state.basis,level,now,event)
                for level,event in review_updates(events)]

    def advance(self, bar, *, now, warmup=False):
        """Return new events only. Caller must not redirect a delayed replay into live output."""
        if self.broken:
            raise ValueError("initialize again after discontinuity")
        if (not isinstance(bar,dict) or bar.get('source_kind')!='standard_ohlcv' or
                bar.get("closed") is not True or type(now) is not int or
                not all(type(bar.get(k)) in (int,float) and isfinite(bar[k]) and bar[k]>0
                        for k in ('open','high','low','close','volume'))):
            raise ValueError("a complete closed standard bar is required")
        basis=(bar.get("symbol"),bar.get("minutes"),bar.get("adjustment"),
               bar.get("source"),bar.get("basis_id"))
        end=bar.get("end")
        if (basis!=self.state.basis or type(end) is not int or end>now or now<self.last_clock
                or type(bar["minutes"]) is not int):
            raise ValueError("inconsistent basis or clock")
        value=(end,bar['open'],bar['high'],bar['low'],bar['close'],bar['volume'])
        if end==self.last_end and value==self.previous:
            return []
        if self.state.count==len(self.state.ends) or end!=self.state.ends[self.state.count]:
            self.broken=True
            raise ValueError("gap, revision, or out of order")
        self.state.feed(end,as_of=now,basis=basis,open_=bar['open'],close=bar['close'],
                        high=bar['high'],low=bar['low'],volume=bar['volume'],
                        volume_basis=bar['basis_id'])
        self.last_end,self.previous=end,value
        self.last_clock=now
        self.last_report=None
        if warmup or now-end>15:
            return []
        return [(level,n) for level,results in self.report().items()
                for n in results['notices'] if n.observed==end and n.stage!='确认前已失效']

    def report(self):
        if self.broken:
            raise ValueError("broken series")
        if self.last_report is None:
            self.last_report=analyze(self.state)
        return self.last_report
