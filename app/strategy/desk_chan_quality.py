"""Private, in-memory review of still-movable strokes on validated, completed bars.

An early hypothesis has its own identity and clock. Its evidence never changes.
A later lock, breach or endpoint replacement is a separate observation.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from math import isfinite

import pandas as pd

from app.factors import core
from app.strategy.desk_chan import ClosedBarMonitor, Leg, patterns, review_updates, timeline
from app.strategy.desk_structure import Structure
from app.strategy.key_levels import build_key_levels
from app.strategy.t_screener import efficiency_ratio
from mcp_server.p0_preview import SHANGHAI


@dataclass(frozen=True)
class Band:
    as_of: int
    low: float
    high: float
    methods: tuple[str, ...]
    tested: bool
    pierced: bool
    held: bool
    closed_through: bool


@dataclass(frozen=True)
class Evidence:
    at: int
    observed: int
    pivot_volume_ratio: float | None
    current_volume_ratio: float | None
    approach_er: float | None
    departure_er: float | None
    prior_band: Band | None
    pullback_score: float | None
    crossed_pivot_bar: bool
    strengths: tuple[str, ...]
    conflicts: tuple[str, ...]
    missing: tuple[str, ...]
    assessment: str

    @property
    def price_shift(self):
        a, b = self.approach_er, self.departure_er
        if a is None or b is None:
            return "缺少可比路径"
        if b >= .4:
            return "下行转强" if a < 0 else "上行占优"
        if b <= -.4:
            return "上行转弱" if a > 0 else "下行占优"
        return "双向拉锯"


def _volume_ratio(s, i):
    # Per-bar volume, never cumulative. Intraday bars are matched by the same
    # time slot over five earlier sessions in the validated exchange grid.
    daily = s.basis[1] == "daily"
    step = 1 if daily else 240 // s.basis[1]
    start = i - 5 * step
    if start < 0:
        return None
    ids = s.volume_basis[start:i+1]
    if not ids[0] or any(k != ids[0] for k in ids):
        return None
    window = s.volumes[start:i+1:step]
    if any(v is None for v in window):
        return None
    return core.volume_ratio(pd.Series(window, dtype=float))


def _signed_er(s, start, end):
    if start < 0 or end - start < 2:
        return None
    if s.basis[1] != "daily" and s.ends[end]-s.ends[start] != (end-start)*60*s.basis[1]:
        return None  # No path across lunch or a session boundary.
    values = s.closes[start:end+1]
    result = float(efficiency_ratio(pd.DataFrame({"price": values}), win=len(values)).iloc[0])
    if not isfinite(result):
        return None
    return result if values[-1] >= values[0] else -result


def _prior_band(s, i, j, side):
    if s.basis[1] != "daily" or i < 60:
        return None
    # The same pure price bands as the website, with no current-day extreme
    # or contemporaneous chip data leaking into the reference.
    cut = slice(i-60, i)
    previous = pd.DataFrame({
        "trade_date": [datetime.fromtimestamp(t, SHANGHAI).strftime("%Y%m%d")
                       for t in s.ends[cut]],
        "close": s.closes[cut], "high": s.highs[cut], "low": s.lows[cut],
    })
    levels = build_key_levels(previous)
    if not levels:
        return None
    sell = side < 0
    band = (next(iter(levels["resistance"]), None) if sell else levels["entry_zone"])
    if not band:
        return None
    lo, hi = band["low"], band["high"]
    touched = s.lows[i] <= hi and s.highs[i] >= lo
    if sell:
        tested = touched and s.highs[i] > s.closes[i-1] and s.closes[i-1] <= hi
        pierced, held = s.highs[i] > hi, s.closes[j] <= lo
        broken = max(s.closes[i:j+1]) > hi
    else:
        tested = touched and s.lows[i] < s.closes[i-1] and s.closes[i-1] >= lo
        pierced, held = s.lows[i] < lo, s.closes[j] >= hi
        broken = min(s.closes[i:j+1]) < lo
    return Band(s.ends[i-1], lo, hi, tuple(band["srcs"]), tested,
                tested and pierced, tested and held, broken)


def evidence(s: Structure, at: int, observed: int, side: int) -> Evidence:
    """Side describes the hypothesis. Measurements use only the visible prefix."""
    if type(side) is not int or side not in (-1, 1) or not at < observed:
        raise ValueError("a prior pivot and direction are required")
    i, j = (s.ends.index(t, 0, s.count) for t in (at, observed))
    buy = side > 0
    pivot_vol, current_vol = _volume_ratio(s, i), _volume_ratio(s, j)
    before, after = _signed_er(s, i-3, i), _signed_er(s, i, j)
    barrier = s.highs[i] if buy else s.lows[i]
    crossed = (s.closes[j] - barrier) * side > 0
    band = _prior_band(s, i, j, side)
    grade = None
    if (buy and s.basis[1] == "daily" and s.basis[2] == "qfq" and i >= 24
            and pivot_vol is not None):
        grade = float(core.pullback_quality_score(
            *(pd.Series(col[:i+1], dtype=float)
              for col in (s.closes, s.volumes, s.opens, s.lows))))
    good, bad, unknown = [], [], []
    if pivot_vol is None:
        unknown.append("极值量无五期可比基准")
    elif pivot_vol < .7:
        good.append("低点缩量" if buy else "高点缩量")
    elif pivot_vol >= 1.3 and not crossed:
        bad.append("极值放量但收盘未反越该K线")
    if current_vol is None:
        unknown.append("观察量无五期可比基准")
    elif current_vol >= 1.3 and after is not None and abs(after) < .15:
        bad.append("放量折返")
    elif current_vol >= 1 and crossed:
        good.append("收盘越过极值K线且量达基准")
    elif current_vol < .7 and crossed:
        bad.append("转向时量仍偏低")
    if before is None or after is None:
        unknown.append("推进路径不足或跨半场")
    if after is not None:
        if side*after <= -.4:
            bad.append("逆向推进占优")
        elif side*after >= .4:
            good.append("价格推进转向" if before is not None and side*before < 0
                        else "同向推进占优")
    if not crossed:
        bad.append("收盘未越过极值K线")
    if band is None:
        unknown.append("无对应的事前日线价带")
    elif band.closed_through:
        bad.append("观察前曾收盘穿越事前价带")
    elif band.held:
        if band.pierced:
            good.append("下穿支撑后收回" if buy else "冲过压力后回落")
        else:
            good.append("触支撑后收回" if buy else "触压力后回落")
    elif band.tested:
        bad.append("触带后未返回有利一侧")
    else:
        unknown.append("极值未实际测试事前价带")
    aligned = (before is not None and after is not None and side*before < 0
               and side*after >= .4 and crossed)
    if bad:
        assessment = "存在反证"
    elif not aligned or pivot_vol is None or current_vol is None:
        assessment = "证据不足"
    elif pivot_vol < .7 and current_vol >= 1:
        assessment = "缩量后转向获量能支持"
    else:
        assessment = "价格转向，缩放量未配合"
    return Evidence(at, observed, pivot_vol, current_vol, before, after, band, grade,
                    crossed, tuple(good), tuple(bad), tuple(unknown), assessment)


@dataclass(frozen=True)
class Observation:
    """The opening record stays immutable, even after the tentative endpoint moves."""
    key: tuple
    label: str
    state: str
    side: int
    at: int
    visible: int
    observed: int
    guard: float
    quality: Evidence | None
    reason: str
    received: int | None = None

    @property
    def priority(self):
        if self.state in ("失效", "已替换"):
            return "状态更新"
        if self.state == "已锁定":
            return "结构复核"
        if (self.quality.assessment == "缩量后转向获量能支持"
                and not self.label.startswith("盘整")):
            return "重点观察"
        return "仅记录"

    @property
    def title(self):
        if self.state == "形成中":
            return f"{self.label}形态待确认 · {self.quality.price_shift}"
        return f"{self.label} · {self.state}"


def _tentative(s):
    """Reuse the exact confirmed rules, changing just the final, still movable leg."""
    a, b = s.origin, s.pending
    if a is None or b is None or b.known != s.ends[s.count-1] or len(s.strokes) < 4:
        return []
    locked = [Leg(x.at, y.at, x.price, y.price, when) for x, y, when in s.strokes]
    test = Leg(a.at, b.at, a.price, b.price, b.known)
    times = s.ends[:s.count]
    hist = core.macd(pd.Series(s.closes, dtype=float))["hist"].tolist()
    _, signals = patterns([*locked, test], times, hist)
    latest = [signal for signal in signals if signal.at == b.at]
    notes = timeline([], latest, times, s.lows, s.highs, s.closes, locked)
    return [n for _, n in review_updates(("stroke", n) for n in notes)
            if n.stage == "结构候选" and n.observed == b.known]


class ObservationBook:
    """Consume each prefix in order. This book cannot publish an order or a message."""
    def __init__(self, state):
        if state.count:
            raise ValueError("begin from an empty series, then warm up silently")
        self.series = state
        self.count = 0
        self.locked = 0
        self.active = {}

    def on_bar(self):
        s = self.series
        if s.count != self.count + 1:
            raise ValueError("each completed prefix is required exactly once")
        now = s.ends[s.count-1]
        new_lock = len(s.strokes) != self.locked
        moved = s.pending is not None and s.pending.known == now
        changes = []
        for key, old in tuple(self.active.items()):
            breached = (s.lows[-1] <= old.guard if old.side > 0 else s.highs[-1] >= old.guard)
            if breached:
                stage, reason = "失效", "已触及失效边界"
            elif old.state == "已锁定":
                continue
            elif new_lock:
                # With immutable preceding legs, all conditions except the guard
                # are unchanged when the very same provisional endpoint locks.
                if s.strokes[-1][1].at != old.at:
                    raise ValueError("unrelated endpoint cannot confirm a watch")
                stage, reason = "已锁定", "同一端点已由反向笔锁定"
            elif moved:
                stage, reason = "已替换", "原端点移动，旧观察结束"
            else:
                continue
            updated = Observation(
                key, old.label, stage, old.side, old.at, old.visible, now, old.guard,
                evidence(s, old.at, now, old.side) if stage == "已锁定" else None, reason)
            changes.append(updated)
            if stage == "已锁定":
                self.active[key] = updated
            else:
                del self.active[key]
        if moved:
            for n in _tentative(s):
                key = (s.basis, "stroke", n.zone_at, n.label, n.side, n.at, now)
                change = Observation(
                    key, n.label, "形成中", n.side, n.at, now, now, n.guard,
                    evidence(s, n.at, now, n.side), "末笔仍可移动，尚未锁定")
                self.active[key] = change
                changes.append(change)
        self.count, self.locked = s.count, len(s.strokes)
        return changes


def replay(state):
    """Reconstruct first-visible evidence and lifecycle without using the final marks."""
    prefix = Structure(state.ends, state.basis)
    book = ObservationBook(prefix)
    observations = []
    for i, t in enumerate(state.ends[:state.count]):
        prefix.feed(t, as_of=t, basis=state.basis, open_=state.opens[i], close=state.closes[i],
                    low=state.lows[i], high=state.highs[i], volume=state.volumes[i],
                    volume_basis=state.volume_basis[i])
        observations.extend(book.on_bar())
    return observations


class WatchMonitor:
    """One minute stream per instrument. Previews stay on the timeline by default."""
    def __init__(self, *args, include_previews=False, **kwargs):
        self.source = ClosedBarMonitor(*args, **kwargs)
        self.book = ObservationBook(self.source.state)
        self.exposed = set()
        self.last_changes = ()
        self.include_previews = include_previews is True

    def advance(self, bar, *, now, warmup=False):
        source = self.source
        self.last_changes = ()
        if not isinstance(bar, dict) or bar.get("volume_kind") != "bar":
            raise ValueError("explicit non-cumulative bar volume required")
        before = source.state.count
        # Only use the grid and validated feed here. Do not run the old review
        # channel in parallel or deliver a duplicate alert through it.
        source.advance(bar, now=now, warmup=True)
        if source.state.count == before:
            return []
        changes = [replace(n, received=now) for n in self.book.on_bar()]
        silent = warmup or now-source.last_end > 15
        if not silent:
            self.last_changes = tuple(changes)
        out = []
        for event in changes:
            if event.state in ("失效", "已替换"):
                if not silent and event.key in self.exposed:
                    out.append(event)
                self.exposed.discard(event.key)
            elif not silent and (event.state == "已锁定" or
                                 (self.include_previews and event.priority == "重点观察")):
                # A new lock is a new observation, even if the earlier preview was silent.
                self.exposed.add(event.key)
                out.append(event)
        return out
