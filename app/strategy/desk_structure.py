"""Closed-bar replay research. No live imports, trading action, or Chan buy/sell labels.

Strict five-normalized-bar spacing. A pivot is visible only once the right bar
has been sealed by a subsequent non-included bar. The last stroke stays open
until an opposite, sufficiently distant pivot is known. Never move a locked end.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite


@dataclass(frozen=True)
class Range:
    high: float
    low: float
    high_time: int
    low_time: int

    def absorb(self, other, rising):
        higher = other.high >= self.high if rising else other.high <= self.high
        lower = other.low >= self.low if rising else other.low <= self.low
        return Range(other.high if higher else self.high, other.low if lower else self.low,
                     other.high_time if higher else self.high_time,
                     other.low_time if lower else self.low_time)


@dataclass(frozen=True)
class Pivot:
    index: int
    side: str
    at: int
    price: float
    known: int


class Structure:
    """One symbol/timeframe/adjustment basis. The supplied calendar is not inferred."""

    def __init__(self, ends, basis):
        self.ends = tuple(ends)
        if (not self.ends or len(self.ends)>7200 or not basis
                or any(type(t) is not int or t <= 0 for t in self.ends)
                or self.ends != tuple(sorted(set(self.ends)))):
            raise ValueError("a bounded ordered calendar and a price basis are required")
        self.basis = basis
        self.count = 0
        self.closes, self.lows, self.highs = [], [], []
        self.opens, self.volumes, self.volume_basis = [], [], []
        self.ranges = []
        self.pending = None
        self.origin = None
        self.fractals = []
        self.strokes = []

    def feed(self, end, *, as_of, basis, high, low, open_, close,
             volume=None, volume_basis=None):
        if (self.count == len(self.ends) or type(end) is not int or end != self.ends[self.count]
                or type(as_of) is not int or as_of < end or basis != self.basis
                or not all(type(v) in (int,float) and isfinite(v) for v in (high,low,open_,close))
                or not 0 < low <= min(open_,close) <= max(open_,close) <= high):
            raise ValueError("missing, open, mixed or malformed bar")
        if volume is not None and (type(volume) not in (int, float)
                                   or not isfinite(volume) or volume <= 0):
            raise ValueError("invalid non-cumulative bar volume")
        self.count += 1
        self.opens.append(open_)
        self.volumes.append(volume)
        self.volume_basis.append(volume_basis)
        self.closes.append(close)
        self.lows.append(low)
        self.highs.append(high)
        b = self.ranges
        bar = Range(high,low,end,end)
        if b and (high-b[-1].high)*(low-b[-1].low) <= 0:
            # Initial direction unknown. Discard that ambiguous prefix.
            b[-1] = bar if len(b)<2 else b[-1].absorb(bar,b[-1].high>b[-2].high)
            return
        b.append(bar)
        if len(b)<4:
            return
        left,mid,right = b[-4:-1]
        if mid.high > max(left.high,right.high) and mid.low > max(left.low,right.low):
            pivot = Pivot(len(b)-3,"top",mid.high_time,mid.high,end)
        elif mid.low < min(left.low,right.low) and mid.high < min(left.high,right.high):
            pivot = Pivot(len(b)-3,"bottom",mid.low_time,mid.low,end)
        else:
            return
        self.fractals.append(pivot)
        tip = self.pending
        if tip is None:
            self.pending = pivot
        elif tip.side == pivot.side:
            if (pivot.price-tip.price)*(1 if pivot.side=="top" else -1) >= 0:
                self.pending = pivot
        elif pivot.index-tip.index>=4 and (pivot.price-tip.price)*(1 if pivot.side=="top" else -1)>0:
            # A more extreme intervening bar invalidates a proposed endpoint.
            span = b[tip.index:pivot.index+1]
            if max(r.high for r in span) != max(tip.price,pivot.price) or min(
                    r.low for r in span) != min(tip.price,pivot.price):
                return
            if self.origin is not None:
                self.strokes.append((self.origin,tip,end))
            self.origin,self.pending=tip,pivot


def daily_replay(raw, factors, days, *, as_of):
    """Use project validation + price adjustment. This is a fixed-anchor shape test only."""
    from app.strategy.mcp_p1_local import _validated_daily, _qfq_or_error
    if as_of.utcoffset() is None or not days or not 1<=len(days)<=7200:
        raise ValueError("invalid clock or calendar")
    symbol = set(raw['ts_code'])
    if len(symbol)!=1 or not all(type(x) is str and x.strip() for x in symbol) or set(factors["ts_code"])!=symbol:
        raise ValueError("one symbol per replay")
    daily = _validated_daily(raw)
    if list(daily["trade_date"]) != list(days) or any(daily["vol"]<=0):
        raise ValueError("require uninterrupted traded days")
    frame = _validated_daily(_qfq_or_error(daily, factors))
    basis=(next(iter(symbol)), "daily", "qfq", days[-1])
    lookup = dict(zip(factors.trade_date.astype(str), factors.adj_factor))
    return _replay_frame(frame,days,as_of,basis,[float(lookup[d]) for d in days])


def index_replay(raw, days, symbol, *, as_of):
    """Only for an identified Tushare index_daily input, never a fallback for equities."""
    from app.strategy.mcp_p1_local import _validated_daily

    if (not days or as_of.utcoffset() is None or not isinstance(symbol,str)
            or not symbol.strip() or set(raw["ts_code"])!={symbol}):
        raise ValueError("one identified index per replay")
    frame = _validated_daily(raw)
    if frame["trade_date"].tolist()!=list(days) or any(frame["vol"]<=0):
        raise ValueError("incomplete index series")
    return _replay_frame(frame,days,as_of,(symbol,"daily","index_points"),[symbol]*len(days))


def _replay_frame(frame,days,as_of,basis,regimes):
    from mcp_server.p0_preview import SHANGHAI
    times = [int(datetime.strptime(day,"%Y%m%d").replace(tzinfo=SHANGHAI,hour=15).timestamp())
             for day in days]
    state=Structure(times,basis)
    for ts,r,regime in zip(times,frame.itertuples(index=False),regimes,strict=True):
        state.feed(ts,as_of=int(as_of.timestamp()),basis=basis,
                   high=r.high,low=r.low,open_=r.open,close=r.close,
                   volume=float(r.vol),volume_basis=regime)
    return state
