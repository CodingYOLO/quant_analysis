"""Price-only Web adapter. The existing scanner is the sole writer to the in-memory tape."""
from collections import defaultdict, deque
from datetime import datetime
import logging
import threading

from app.strategy import theme_focus as calc
from mcp_server import theme_contract as wire
from mcp_server.closed_research import _version
from mcp_server.p0_preview import SHANGHAI, market_state
from mcp_server.v3_research_contract import MAPS

log = logging.getLogger(__name__)
_lock = threading.Lock()
_frames = deque(maxlen=72)
_inputs = None
_page = None
_PHASES = ("continuous_am", "continuous_pm")


def _versions(root, week, day):
    paths = [(root / key / (week+".parquet"), 2 << 20) for key in MAPS]
    paths += [(root/"factor_table"/(day+"_v45.parquet"), 32 << 20),
              (root/"tushare_daily"/(day+".parquet"), 4 << 20)]
    result = []
    for path, size in paths:
        try:
            token = _version(path, size)
        except (OSError, ValueError):
            token = None
        result.append((path, token))
    return tuple(result)


def _read_maps(versions, now):
    import pyarrow.parquet as pq
    from app.factors.theme_wide import _is_junk_concept
    from app.strategy.realtime_hub import _is_a_stock

    groups, stamps = {}, {}
    for folder, (path, sig) in zip(MAPS, versions):
        if not sig:
            continue
        written = datetime.fromtimestamp(sig[3]/1e9, SHANGHAI)
        if written > now or written.strftime("%GW%V") != now.strftime("%GW%V"):
            continue
        try:
            local = defaultdict(set)
            with pq.ParquetFile(path) as pf:
                meta = pf.metadata
                wire.require(0 < meta.num_rows <= 450000 and meta.num_row_groups <= 128 and
                             sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups)) <= 16 << 20)
                for batch in pf.iter_batches(16384, columns=["concept_name","member_code"], use_threads=False):
                    pairs = batch.to_pydict()
                    for name, code in zip(pairs["concept_name"], pairs["member_code"]):
                        if (wire.label(name) and name not in groups and type(code) is str
                                and len(code) == 9 and code[:6].isascii() and code[:6].isdigit()
                                and code[6:] in (".SH",".BJ",".SZ") and _is_a_stock(code)):
                            local[name].add(code)
                    wire.require(len(local) <= 5000)
            accepted = {n: v for n, v in local.items() if not _is_junk_concept(n) and 5 <= len(v) <= 900}
            if accepted:
                stamps[folder] = written.isoformat()
                groups.update(accepted)
        except (KeyError, OSError, ValueError, TypeError):
            continue
    wire.require(groups and len(groups) <= 5000 and sum(map(len, groups.values())) <= 450000)
    return groups, stamps


def _read_factors(root, versions, now, day):
    """No proxy winner rates. Omit unverified daily joins; prices remain independently useful."""
    import pyarrow.parquet as pq
    from mcp_server.factor_screen_preview import load_existing_factor_cache
    try:
        for path, sig in versions[-2:]:
            wire.require(sig and day+"1500" <= datetime.fromtimestamp(sig[3]/1e9, SHANGHAI).strftime("%Y%m%d%H%M")
                         and sig[3] <= now.timestamp()*1e9)
            with pq.ParquetFile(path) as pf:
                meta = pf.metadata
                wire.require(4000 <= meta.num_rows <= 10000 and meta.num_row_groups <= 128 and
                             sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups)) <= 96 << 20)
        df, info = load_existing_factor_cache(root, as_of_date=now.strftime("%Y%m%d"),
                                               required_day=day, selected_keys=["ma20_up"])
        wire.require(df is not None and info["daily_cross_checked"] and info["factor_date"].replace("-","") == day)
        factors = {}
        for r in df.to_dict("records"):
            if not wire.label(r["industry"]):
                r["industry"] = None
            if not wire.label(r["name"]):
                r["name"] = None
            factors[r["ts_code"]] = r
        return factors, info["modified_at_shanghai"]
    except (KeyError, OSError, ValueError, TypeError):
        return {}, None


def _context(now):
    from app.web.mcp_readonly import _cache_dir, _session
    from app.config import get_settings
    active, day = _session(now)
    phase = market_state(now, active)["market_state"]
    wire.require(active is True and phase in _PHASES and day and day < now.strftime("%Y%m%d"))
    root = _cache_dir()
    wire.require(not get_settings().fullpush_demo and not root.is_symlink())
    return root, now.strftime("%GW%V"), day, phase


def _input(now, context):
    global _inputs
    root, week, day, _ = context
    versions = _versions(root, week, day)
    key = (context, versions)
    if _inputs is not None and _inputs[0] == key:
        return _inputs
    groups, stamps = _read_maps(versions, now)
    factors, at = _read_factors(root, versions, now, day)
    wire.require(versions == _versions(root, week, day))
    _inputs = (key, groups, stamps, factors, at)
    return _inputs


def _sample():
    from app.web.mcp_readonly import _sample as web_sample
    rows, body = web_sample("sector")
    now = datetime.fromtimestamp(body["sample_at_epoch"], SHANGHAI)
    status = body["status"]
    phase = status["market_state"]
    wire.require(body["live"] is True and body["data_kind"] == "REAL" and
                 status["source"] == "全推" and status["trade_day_confirmed"] is True and
                 status["feed_running"] is True and status["freshness"] == "live" and
                 phase in _PHASES and market_state(now, True)["market_state"] == phase)
    hour, minute = (9, 30) if phase == "continuous_am" else (13, 0)
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
    prices = calc.price_sample(rows, now.timestamp(), start)
    wire.require(prices and now.timestamp()-max(q["ts"] for q in prices.values()) <= 15)
    return now, prices, body


def record():
    """Scanner only. Failed reads invalidate continuity, including before the next session."""
    with _lock:
        try:
            now = datetime.now(SHANGHAI)
            if market_state(now, None)["clock_phase"] not in _PHASES:
                _frames.clear()
                return
            context = _context(now)
            key = _input(now, context)[0]
            at, prices, _ = _sample()
            wire.require(_context(at) == context and _versions(*context[:3]) == key[1])
            if _frames and (_frames[-1][1] != key or not 0 < at.timestamp()-_frames[-1][0] <= calc.MAX_GAP):
                _frames.clear()
            _frames.append((at.timestamp(), key, {c: q["pct_chg"] for c,q in prices.items()}))
        except Exception:
            _frames.clear()
            log.debug("题材连续样本不可用", exc_info=True)


def calculate(args, prices, groups, factors, windows, *, page=False):
    if args["industry"] and not factors:
        raise ValueError("No verified industry labels")
    rows = calc.rank_themes(prices, groups, factors, args["industry"])
    if args["order"] == "gain":
        rows.sort(key=lambda r: r["gain_rank"])
    if args["theme"]:
        picks = [r for r in rows if r["theme"] == args["theme"]]
    else:
        picks = calc.distinct(rows, 12 if page else 5)
    result = dict(eligible=len(rows), total=len(groups), rows=[
        calc.display(r, prices, factors, windows, page or (args["with_stocks"] and i == 0))
        for i,r in enumerate(picks)])
    if page:
        # Full eligible set, no inflow preselection or duplicate removal in this view.
        result["gains"] = [dict(concept=r["theme"], avg_pct=r["avg"], n=r["n"])
                           for r in sorted(rows, key=lambda r:r["gain_rank"])[:20]]
        # Reverse index for the headline industries; no assumption that concepts are nested.
        by_ind = defaultdict(set)
        for c in prices:
            name = factors.get(c, {}).get("industry")
            if name:
                by_ind[name].add(c)
        leaders = sorted((n for n,cs in by_ind.items() if len(cs) >= 5),
                         key=lambda n: (-calc._avg([prices[c]["pct_chg"] for c in by_ind[n]]),n))[:5]
        result["industries"] = {}
        for ind in leaders:
            selected = calc.rank_themes(prices, groups, factors, ind)
            result["industries"][ind] = [
                calc.display(r, prices, factors, windows, True) for r in calc.distinct(selected, 5)]
    return result


def _build(args, page):
    ctx = _context(datetime.now(SHANGHAI))
    key, groups, stamps, factors, at = _input(datetime.now(SHANGHAI), ctx)
    now, prices, body = _sample()
    wire.require(_context(now) == ctx)
    windows = calc.intervals(_frames, now.timestamp(), key)
    result = calculate(args, prices, groups, factors, windows, page=page)
    after = datetime.now(SHANGHAI)
    wire.require(_context(after) == ctx and _versions(*ctx[:3]) == key[1]
                 and 0 <= (after-now).total_seconds() <= 5)
    times = [r["ts"] for r in prices.values()]
    result.update(week=ctx[1], maps=stamps, factor_day=ctx[2] if at else None, factor_at=at,
                  newest=max(times), oldest=min(times), sample=len(prices))
    return {k:body[k] for k in ("status","sample_at_epoch","data_kind","trade_date","source",
                               "provisional","live")} | dict(selection=args,focus=result)


def research(args):
    with _lock:
        return _build(wire.selection(args), False)


def board_focus():
    """Never attach to the shared TTL dict, replay files or the family board."""
    global _page
    try:
        now = datetime.now(SHANGHAI)
        if market_state(now,None)["clock_phase"] not in _PHASES:
            return dict(available=False, reason="仅在连续交易时段显示，午休后重新积累窗口")
        from app.web.mcp_readonly import _sample_status
        with _lock:
            now = datetime.now(SHANGHAI)
            state = _sample_status()
            wire.require(state["freshness"] == "live" and state["source"] == "全推"
                         and state["market_state"] in _PHASES and state["trade_day_confirmed"] is True)
            ctx = _context(now)
            if _page and _page[0] == (ctx, _versions(*ctx[:3])):
                cached = _page[1]
                if (0 <= now.timestamp()-cached["stamp"] < 8 and now.timestamp()-cached["newest"] <= 15
                        and now.timestamp()-cached["oldest"] <= 300):
                    return cached
            body = _build(wire.selection({}), True)
            stamp = body["sample_at_epoch"]
            result = dict(body["focus"], available=True, stamp=stamp,
                          as_of=datetime.fromtimestamp(stamp, SHANGHAI).strftime("%H:%M:%S"))
            _page = (_inputs[0], result)
            return result
    except Exception:
        _page = None
        log.debug("题材快照不可用", exc_info=True)
        return dict(available=False, reason="行情、交易日或本周成分未通过核验，暂停排名")
