"""Private, point-in-time market replay. No provider calls, personal lists or order flow inference."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
from statistics import median
import tempfile
import threading
import time
import zlib

from app.strategy import theme_focus as calc
from mcp_server.factor_screen_preview import cached_session
from mcp_server.p0_preview import SHANGHAI, market_state
from mcp_server.theme_contract import label, require
from mcp_server.v3_research import Archive, BAD, money

log = logging.getLogger(__name__)
_FOLDER = "market_replay_v1"
_MAX_FILE = 2 << 20
_MAX_RAW = 8 << 20
_RESERVE = 2 << 30
_BUDGET = 8 << 30
_BAD_FRAME = BAD + (zlib.error, RecursionError)
_reader = threading.BoundedSemaphore(1)
_start = threading.Lock()
_thread = None
_PHASES = ("continuous_am", "continuous_pm")
TIMES = tuple(f"{h:02d}:{m:02d}" for begin in (570, 780)
              for h, m in (divmod(begin + 5*i, 60) for i in range(24)))
_CODE = re.compile(r"[0-9]{6}\.(?:SH|SZ|BJ)")
_DAY = re.compile(r"[0-9]{8}")
_INDEX = {"000001.SH": "上证", "399001.SZ": "深成指", "399006.SZ": "创业板", "000688.SH": "科创50"}


def _slot(at):
    """First minute and a half of each bucket only. Record the actual clock, never backfill."""
    if market_state(at, True)["market_state"] not in _PHASES:
        return None
    if at.minute % 5 * 60 + at.second >= 90:
        return None
    return TIMES.index(f"{at.hour:02d}:{at.minute // 5 * 5:02d}")


def _stock(code, price, factors, net=None):
    f = factors.get(code, {})
    return dict(code=code, name=f.get("name") if label(f.get("name")) else code[:6],
                industry=f.get("industry") if label(f.get("industry")) else None,
                price=price["price"], pct=round(price["pct_chg"], 3),
                age=price.get("age"), turnover=price.get("turnover"),
                net=round(net, 6) if net is not None else None)


def _leaders(rows, prices, factors, net, *, themes=False):
    """Retain all qualifying sector summaries on disk. Never infer a catalyst or trade identity."""
    result = []
    for r in rows:
        codes = r["_codes"]
        ordered = sorted(codes, key=lambda c: (-prices[c]["pct_chg"], c))
        pair = [ordered[0], ordered[-1]]
        if not themes and net is not None and all(c in net for c in codes):
            amount = round(math.fsum(net[c] for c in codes), 3)
        else:
            amount = None
        result.append(dict(name=r["theme"], n=r["n"], up=r["up"], mapped=r["mapped"],
                           mid=r["median"], avg=r["avg"], rest=r["rest"], net=amount,
                           stocks=[_stock(c, prices[c], factors, (net or {}).get(c)) for c in pair]))
    result.sort(key=lambda r: (-r["mid"], -r["avg"], r["name"]))
    return result


def _summarize(at, prices, factors, groups, total, *, kind="l1", net=None, indices=None,
               amount=None, mapping=None):
    require(0 < len(prices) <= total <= 10000)
    industries = defaultdict(set)
    for c, f in factors.items():
        if label(f.get("industry")):
            industries[f["industry"]].add(c)
    ind = calc.rank_themes(prices, industries, factors)
    th = calc.rank_themes(prices, groups, factors)
    pct = [p["pct_chg"] for p in prices.values()]
    return dict(day=at.strftime("%Y%m%d"), kind=kind, clock=at.strftime("%H:%M:%S"),
                n=len(pct), total=total, up=sum(x > 0 for x in pct), down=sum(x < 0 for x in pct),
                strong=sum(x >= 5 for x in pct), weak=sum(x <= -5 for x in pct),
                mid=round(median(pct), 3), avg=round(math.fsum(pct)/len(pct), 3),
                amount=amount, net=round(math.fsum(net.values()), 3) if net else None,
                netN=len(net) if net else 0, indices=indices or {}, mapping=mapping,
                sectors=_leaders(ind, prices, factors, net),
                themes=_leaders(th, prices, factors, None, themes=True))


def _pack(value):
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    require(len(raw) <= _MAX_RAW)
    return zlib.compress(raw, 3)


def _unpack(data):
    obj = zlib.decompressobj()
    plain = obj.decompress(data, _MAX_RAW+1)
    require(obj.eof and not obj.unused_data and len(plain) <= _MAX_RAW)
    return json.loads(plain)


def _save(root, at, slot, summary, stocks):
    """No-overwrite atomic publication, quota never prunes earlier trading days."""
    require(slot == _slot(at) and slot is not None and summary["kind"] == "l1")
    require(summary["n"] == len(stocks) and summary["day"] == at.strftime("%Y%m%d"))
    first, second = _pack(summary), _pack(stocks)
    payload = len(first).to_bytes(4, "big") + first + second
    content = hashlib.sha256(payload).digest() + payload
    require(len(content) <= _MAX_FILE and root.is_dir() and not root.is_symlink())
    base = root / _FOLDER
    directory = base / summary["day"]
    for folder in (base, directory):
        require(not folder.is_symlink())
        folder.mkdir(exist_ok=True, mode=0o700)
    path = directory / f"{slot:02}.frame"
    if path.exists():
        return False
    require(shutil.disk_usage(base).free >= _RESERVE+len(content))
    used = sum(p.stat().st_size for d in base.iterdir() if not d.is_symlink() and d.is_dir()
               for p in d.glob("*.frame") if not p.is_symlink())
    require(used + len(content) <= _BUDGET)
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return True


def _index_sample(at):
    """Only direct, dated observations from the same hub. No refresh of the Sina cache."""
    from app.strategy.realtime_hub import snapshot

    data, external = snapshot().read_l1(list(_INDEX))
    beginning = at.replace(hour=9 if at.hour < 12 else 13, minute=30 if at.hour < 12 else 0,
                           second=0, microsecond=0).timestamp()
    result = {}
    for code, name in _INDEX.items():
        row = data.get(code)
        if not isinstance(row, dict) or code in external or row.get("ts_code") != code:
            continue
        if not all(calc.finite(row.get(k)) and row[k] > 0 for k in ("ts", "price", "prev_close")):
            continue
        if max(beginning, at.timestamp()-60) <= row["ts"] <= at.timestamp():
            delta = 100*(row["price"]/row["prev_close"]-1)
            if calc.finite(row.get("pct_chg")) and abs(delta-row["pct_chg"]) <= .011:
                result[name] = round(delta, 2)
    return result


def _capture(root, now):
    """Use already-running website L1 and immutable classifications, never fetch to fill a gap."""
    from app.strategy import theme_focus_live as live
    from app.config import get_settings

    slot = _slot(now)
    if slot is None or get_settings().fullpush_demo:
        return False
    day = now.strftime("%Y%m%d")
    folder = root / _FOLDER / day
    if (folder/f"{slot:02}.frame").exists():
        return True
    at, prices, body = live._sample()
    require(_slot(at) == slot and now.date() == at.date() and 0 <= (at-now).total_seconds() < 10)
    trading, prior = cached_session(root, at)
    require(trading is True)
    total = body["coverage"]["snapshot_a_shares"]
    # A recent market-wide tick is not enough. Exclude stale individual quotes too.
    quotes = {c: dict(price=q["price"], pct_chg=q["pct_chg"], age=math.ceil(at.timestamp()-q["ts"]))
              for c, q in prices.items() if _CODE.fullmatch(c) and 0 <= at.timestamp()-q["ts"] <= 60}
    require(len(quotes) >= 1000 and len(quotes) >= .70 * total)
    groups, factors, mapping = {}, {}, None
    # The original scanner atomically replaces its immutable input tuple.
    saved = live._inputs
    if saved:
        key, candidates, _, fields, _ = saved
        context, versions = key
        if (context[0] == root and context[1] == at.strftime("%GW%V")
                and context[2] == prior
                and context[3] == market_state(at, True)["market_state"]
                and versions == live._versions(*context[:3])):
            groups, factors = candidates, fields
            mapping = f"{context[2]} 行业 · {context[1]} 题材"
    # Same sample as breadth. Never use disputed inner/outer or lot multipliers.
    amounts = [prices[c].get("amount") for c in quotes]
    for q, value in zip(quotes.values(), amounts):
        if calc.finite(value) and 0 < value < 1e14:
            q["turnover"] = round(value/1e8, 4)
    amount = (round(math.fsum(amounts)/1e8, 2)
              if all(calc.finite(x) and 0 < x < 1e14 for x in amounts) else None)
    frame = _summarize(at, quotes, factors, groups, total, amount=amount, mapping=mapping,
                       indices=_index_sample(at))
    stocks = {c: _stock(c, q, factors) for c, q in quotes.items()}
    return _save(root, at, slot, frame, stocks)


def _loop(root):
    last = None
    while True:
        now = datetime.now(SHANGHAI)
        key = (now.date(), _slot(now))
        if key[1] is not None and last != key:
            try:
                if _capture(root, now):
                    last = key
            except Exception as exc:
                log.warning("行情回顾本档未写入 %s %s", key[1], type(exc).__name__)
        time.sleep(30)


def start_if_enabled():
    """Disabled by default. A separate writer cannot stall the original scanner."""
    global _thread
    if os.environ.get("ASTOCK_REPLAY_RECORD") != "1":
        return
    from app.config import get_settings
    settings = get_settings()
    if settings.fullpush_demo:
        return
    with _start:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_loop, args=(settings.cache_dir,),
                                       name="market-replay", daemon=True)
            _thread.start()



def _member(stocks, query):
    if not query:
        return None
    if _CODE.fullmatch(query):
        return stocks.get(query)
    matches = [s for c, s in stocks.items() if c[:6] == query or s["name"] == query]
    return matches[0] if len(matches) == 1 else None


def _project(frame, stock, group=""):
    # Keep only the published fields, never a raw table or personal metadata.
    out = {k: frame[k] for k in ("kind", "clock", "n", "total", "up", "down", "mid", "avg",
                                    "strong", "weak", "amount", "net", "netN", "indices", "mapping")}
    for field in ("sectors", "themes"):
        rows = frame[field]
        out[field+"N"] = len(rows)
        out[field] = [dict(r, rank=i+1) for i, r in enumerate(rows)
                      if i < 8 or i >= len(rows)-5 or r["name"] == group]
    out["stock"] = stock
    return out


def _read(root, day, slot, now, query, group):
    folder = root / _FOLDER
    path = folder/day/f"{slot:02}.frame"
    require(not any(p.is_symlink() for p in (root, folder, path.parent, path)))
    with path.open("rb") as stream:
        require(os.fstat(stream.fileno()).st_size <= _MAX_FILE)
        stored = stream.read(_MAX_FILE + 1)
    require(36 < len(stored) <= _MAX_FILE and hashlib.sha256(stored[32:]).digest() == stored[:32])
    end = int.from_bytes(stored[32:36], "big") + 36
    require(36 < end < len(stored))
    frame = _unpack(stored[36:end])
    at = datetime.strptime(day+frame["clock"], "%Y%m%d%H:%M:%S").replace(tzinfo=SHANGHAI)
    require(frame["day"] == day and _slot(at) == slot and at <= now and frame["kind"] == "l1"
            and 1000 <= frame["n"] <= frame["total"] <= 10000
            and frame["up"] + frame["down"] <= frame["n"] and frame["net"] is None)
    stock = _member(_unpack(stored[end:]), query) if query else None
    return _project(frame, stock, group)


def _endpoints(root, day, now, query, group):
    """Historical bars are retrospective. Never show the close as an intermediate frame."""
    from app.nodes import rotation_story as story
    from app.strategy import theme_focus_live as live
    # No later backfilled classifications. Only accept day files available by that night.
    day_end = datetime.strptime(day, "%Y%m%d").replace(tzinfo=SHANGHAI) + timedelta(days=1, microseconds=-1)
    asof = min(now, day_end)
    a = Archive(root, asof, [day])
    df = story._prices(a, day)
    fields, mapping = {}, None
    info = story._optional(story._mapping, a)
    if info:
        data, mapping = info
        fields = data.to_dict("index")
    versions = live._versions(root, asof.strftime("%GW%V"), None)
    try:
        groups, _ = live._read_maps(versions, asof, allow_empty=True)
    except BAD:
        groups = {}
    if groups:
        mapping = f"{mapping or '行业缺档'} · {asof:%GW%V} 题材"
    net = story._optional(money, a, day)
    net = net[net.index.isin(df.index)].to_dict() if net is not None else None
    indices = {}
    for code, name in _INDEX.items():
        pct = story._optional(story._index, a, code)
        if pct is not None:
            indices[name] = pct
    endpoints = []
    for opening in (True, False):
        quotes = {r.Index: {"price": float(r.open if opening else r.close),
                            "turnover": None if opening else round(float(r.amount)/1e5, 4),
                            "pct_chg": float(r.gap if opening else r.pct_chg)}
                  for r in df.itertuples() if not opening or math.isfinite(r.gap)}
        if not quotes:
            endpoints.append(None)
            continue
        flow = None if opening else net
        item = _summarize(asof, quotes, fields, groups, len(df),
                          kind="open" if opening else "close", net=flow, mapping=mapping,
                          amount=None if opening else round(float(df.amount.sum())/1e5, 2),
                          indices=None if opening else indices)
        item["clock"] = "开盘价" if opening else "收盘价"
        picked = None
        if query:
            picked = _member({c: _stock(c, q, fields, (flow or {}).get(c))
                              for c, q in quotes.items()}, query)
        endpoints.append(_project(item, picked, group))
    a.check()
    require(versions == live._versions(root, asof.strftime("%GW%V"), None))
    return endpoints


def available(root, now):
    ceiling = now.strftime("%Y%m%d")
    result = set()
    for folder in (root/_FOLDER, root/"tushare_daily"):
        if not folder.is_dir() or folder.is_symlink():
            continue
        for path in folder.iterdir():
            if path.is_symlink():
                continue
            if folder.name == _FOLDER:
                if not path.is_dir() or not any(path.glob("??.frame")):
                    continue
                key = path.name
            elif path.is_file() and path.suffix == ".parquet":
                key = path.stem
                stamp = datetime.fromtimestamp(path.stat().st_mtime, SHANGHAI)
                if stamp > now or stamp.hour < 15 or stamp.strftime("%Y%m%d") != key:
                    continue
            else:
                continue
            if _DAY.fullmatch(key) and key <= ceiling and (
                    key < ceiling or now.hour >= 15 or folder.name == _FOLDER):
                result.add(key)
    return sorted(result, reverse=True)


def playback(root: Path, day: str, query: str = "", *, group="", now=None):
    """Single-day, authenticated projection. Missing/corrupt slots are explicit gaps."""
    now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    require(not root.is_symlink() and _DAY.fullmatch(day) and day <= now.strftime("%Y%m%d"))
    start = datetime.strptime(day, "%Y%m%d").replace(tzinfo=SHANGHAI)
    require(not query or (len(query) <= 40 and label(query)))
    require(not group or label(group))
    sessions = [start.replace(hour=int(k[:2]), minute=int(k[3:])) for k in TIMES]
    frames = [None] * 50
    missing, bad = [], []
    if not _reader.acquire(blocking=False):
        raise BlockingIOError("busy")
    try:
        for i, scheduled in enumerate(sessions):
            if scheduled > now:
                continue
            try:
                frames[i+1] = _read(root, day, i, now, query, group)
            except FileNotFoundError:
                if now >= scheduled + timedelta(seconds=90):
                    missing.append(i+1)
            except _BAD_FRAME:
                bad.append(i+1)
        closed = now >= start.replace(hour=15, minute=2)
        if closed:
            try:
                require(cached_session(root, start.replace(hour=16)) == (True, day))
                frames[0], frames[-1] = _endpoints(root, day, now, query, group)
            except BAD:
                log.debug("行情回顾未核实收盘分区，保留盘中记录")
        # An exact name can move to a different code. Never splice two price histories.
        choices = {f["stock"]["code"] for f in frames if f and f["stock"]}
        if len(choices) > 1:
            for f in frames:
                if f:
                    f["stock"] = None
        return dict(day=day, frames=frames, times=["开盘", *TIMES, "收盘"],
                    samples=sum(bool(f) for f in frames[1:-1]), closed=closed,
                    missing=missing, bad=bad, ambiguous=len(choices)>1,
                    recording=os.environ.get("ASTOCK_REPLAY_RECORD") == "1" and
                              _thread is not None and _thread.is_alive())
    finally:
        _reader.release()
