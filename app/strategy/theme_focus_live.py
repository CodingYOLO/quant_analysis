"""Price-only Web adapter. The existing scanner is the sole writer to the in-memory tape."""
from collections import defaultdict, deque
from datetime import datetime
from hashlib import sha256
import logging
import math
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
_share_page = None  # Never key the market-only view by a personal watch list.
_watch_labels = None
_PHASES = ("continuous_am", "continuous_pm")


def _versions(root, week, day):
    paths = [(root / key / (week+".parquet"), 2 << 20) for key in MAPS]
    if day:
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


def _read_maps(versions, now, *, allow_empty=False):
    import pyarrow as pa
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
            # Weekly maps repeat the same pairs. Apply V3's bounded Arrow scan
            # before materialising Python objects. Count distinct pairs in memory.
            local = defaultdict(set)
            kept = sum(map(len, groups.values()))
            scanned = 0
            with pq.ParquetFile(path) as pf:
                meta = pf.metadata
                wire.require(0 < meta.num_rows <= 128 * 16384 and 0 < meta.num_row_groups <= 128 and
                             sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups)) <= 16 << 20)
                for batch in pf.iter_batches(16384, columns=["concept_name","member_code"], use_threads=False):
                    wire.require(0 < len(batch) <= 16384 and batch.nbytes <= 16 << 20)
                    scanned += len(batch)
                    pairs = pa.Table.from_batches([batch]).group_by(
                        ["concept_name", "member_code"], use_threads=False).aggregate([]).to_pydict()
                    for name, code in zip(pairs["concept_name"], pairs["member_code"]):
                        if (name not in groups and wire.label(name) and type(code) is str
                                and len(code) == 9 and code[:6].isascii() and code[:6].isdigit()
                                and code[6:] in (".SH",".BJ",".SZ") and _is_a_stock(code)):
                            members = local[name]
                            # A 901st member disqualifies the group. Never truncate it into eligibility.
                            if len(members) <= 900 and code not in members:
                                kept += 1
                                wire.require(kept <= 450000 and len(local) <= 5000)
                                members.add(code)
                wire.require(scanned == meta.num_rows and _version(path, 2 << 20) == sig)
            accepted = {n: v for n, v in local.items() if not _is_junk_concept(n) and 5 <= len(v) <= 900}
            if accepted:
                stamps[folder] = written.isoformat()
                groups.update(accepted)
        except (KeyError, OSError, ValueError, TypeError):
            continue
    wire.require((groups or allow_empty) and len(groups) <= 5000 and sum(map(len, groups.values())) <= 450000)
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


def _input(now, context, *, allow_empty=False):
    global _inputs
    root, week, day, _ = context
    versions = _versions(root, week, day)
    key = (context, versions)
    if _inputs is not None and _inputs[0] == key:
        wire.require(allow_empty or _inputs[1])
        return _inputs
    groups, stamps = _read_maps(versions, now, allow_empty=allow_empty)
    factors, at = _read_factors(root, versions, now, day) if day else ({}, None)
    wire.require(versions == _versions(root, week, day))
    _inputs = (key, groups, stamps, factors, at)
    return _inputs


def _classify(codes, groups, factors):
    """Static memberships, independent of quote coverage, gain and flow ranks."""
    labels = {code: [] for code in codes}
    wanted = set(codes)
    for name, members in groups.items():
        for code in wanted.intersection(members):
            labels[code].append((len(members), name))
    return {c: (factors.get(c, {}).get("industry"), tuple(n for _, n in sorted(labels[c])))
            for c in codes}


def personal_watch(board):
    """Copy only the owner's rows. Never change the shared TTL board or saved replay."""
    global _watch_labels
    try:
        from app.config import get_settings
        from app.strategy.intraday_desk import scope
        from app.web.mcp_readonly import _cache_dir, _session

        rows = board.get("watch")
        codes = scope(rows)
        if not codes or get_settings().fullpush_demo:
            return board
        with _lock:
            now = datetime.now(SHANGHAI)
            today = now.strftime("%Y%m%d")
            if board.get("today", today) != today:
                return board
            # Keep the same pre-open industry baseline through lunch and close replay.
            active, day = _session(now.replace(hour=9, minute=0, second=0, microsecond=0))
            root = _cache_dir()
            wire.require(not root.is_symlink() and (not day or day < today))
            week = now.strftime("%GW%V")
            ctx = root, week, day, market_state(now, active)["market_state"]
            key, groups, stamps, factors, at = _input(now, ctx, allow_empty=True)
            if not _watch_labels or _watch_labels[0] != (key, codes):
                _watch_labels = ((key, codes), _classify(codes, groups, factors))
            labels = _watch_labels[1]
        watch = []
        for row in rows:
            industry, concepts = labels.get(row.get("ts_code"), (None, ()))
            watch.append(dict(row, industry=industry, concepts=list(concepts),
                              industry_day=day if at else None, concept_week=week if stamps else None))
        return dict(board, watch=watch)
    except Exception:
        log.debug("自选行业及概念暂不可用", exc_info=True)
        return board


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


class _Changes(dict):
    """Keep the historical ranking input intact and flag older prints for personal comparisons."""
    __slots__ = ("stale",)

    def __init__(self, prices, stamp):
        super().__init__((c, q["pct_chg"]) for c, q in prices.items())
        self.stale = frozenset(c for c, q in prices.items() if not 0 <= stamp-q["ts"] <= 15)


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
            _frames.append((at.timestamp(), key, _Changes(prices, at.timestamp())))
        except Exception:
            _frames.clear()
            log.debug("题材连续样本不可用", exc_info=True)


def _distribution(row, prices):
    """Count flat and falling quotes on the exact universe used for up and n."""
    flat = sum(prices[c]["pct_chg"] == 0 for c in row["_codes"])
    return dict(flat=flat, down=row["n"] - row["up"] - flat)


def _breadth(row, prices, windows):
    # Web aggregates only. Keep membership and raw quotes out of the board.
    summary = {k: row[k] for k in ("n", "mapped", "up", "hot", "avg", "median", "rest",
                                    "limits", "limit_n")}
    return dict(summary, **_distribution(row, prices),
                windows=calc.movement(row["_codes"], prices, windows))


def _page_theme(row, prices, factors, windows, rates, stocks):
    result = dict(calc.display(row, prices, factors, windows, stocks), **_distribution(row, prices))
    result["breadth_compare"] = None
    if row["ref"] is not None:
        # Weight industry up-rates by the very same securities as the price comparison.
        paired = [(c, rates.get(factors.get(c, {}).get("industry"))) for c in row["_codes"]]
        paired = [(c, rate) for c, rate in paired if rate is not None]
        if len(paired) == row["ref_n"]:
            up = sum(prices[c]["pct_chg"] > 0 for c, _ in paired)
            ref = 100 * math.fsum(rate for _, rate in paired) / len(paired)
            result["breadth_compare"] = dict(up=up, n=len(paired), ref=round(ref, 4),
                                             gap=round(100 * up / len(paired) - ref, 4))
    return result


def calculate(args, prices, groups, factors, windows, *, page=False, stocks=True):
    if args["industry"] and not factors:
        raise ValueError("No verified industry labels")
    rows = calc.rank_themes(prices, groups, factors, args["industry"])
    if args["order"] == "gain":
        rows.sort(key=lambda r: r["gain_rank"])
    if args["theme"]:
        picks = [r for r in rows if r["theme"] == args["theme"]]
    else:
        picks = calc.distinct(rows, 12 if page else 5)
    result = dict(eligible=len(rows), total=len(groups))
    if not page:
        result["rows"] = [calc.display(r, prices, factors, windows, args["with_stocks"] and i == 0)
                          for i, r in enumerate(picks)]
        return result
    # Full eligible set, no inflow preselection or duplicate removal in this view.
    result["gains"] = [dict(concept=r["theme"], avg_pct=r["avg"], n=r["n"])
                       for r in sorted(rows, key=lambda r:r["gain_rank"])[:20]]
    # Always count unique securities, never sum overlapping concept counts.
    market = calc.rank_themes(prices, {"market": set(prices)}, {})
    result["market"] = _breadth(market[0], prices, windows) if market else None
    if result["market"]:
        result["market"].pop("mapped")  # The snapshot denominator comes from the feed.
    # Prior-close labels determine the denominator, including absent/stale quotes.
    by_ind = defaultdict(set)
    for c, factor in factors.items():
        name = factor.get("industry")
        if name and isinstance(c, str) and len(c) == 9 and calc.CODE.fullmatch(c):
            by_ind[name].add(c)
    sectors = sorted(calc.rank_themes(prices, by_ind, {}), key=lambda r: r["gain_rank"])
    result["sector_total"] = len(by_ind)
    result["sectors"] = [dict(name=r["theme"], **_breadth(r, prices, windows)) for r in sectors]
    rates = {s["name"]: s["up"] / s["n"] for s in result["sectors"]}
    result["rows"] = [_page_theme(r, prices, factors, windows, rates, stocks) for r in picks]
    result["industries"] = {}
    for sector in sectors[:5]:
        ind = sector["theme"]
        selected = calc.rank_themes(prices, groups, factors, ind)
        result["industries"][ind] = [
            _page_theme(r, prices, factors, windows, rates, stocks) for r in calc.distinct(selected, 5)]
    return result


def _build(args, page, desk_input=None, *, stocks=True):
    ctx = _context(datetime.now(SHANGHAI))
    key, groups, stamps, factors, at = _input(datetime.now(SHANGHAI), ctx, allow_empty=page and desk_input is not None)
    now, prices, body = _sample()
    wire.require(_context(now) == ctx)
    windows = calc.intervals(_frames, now.timestamp(), key)
    result = calculate(args, prices, groups, factors, windows, page=page, stocks=stocks)
    if page and result["market"]:
        total = body.get("coverage", {}).get("snapshot_a_shares")
        result["market"]["snapshot"] = total if type(total) is int and total >= len(prices) else None
    if page and desk_input is not None:
        try:
            from app.strategy import intraday_desk as desk
            codes, version, tail = desk_input[:3]
            stable = desk.levels_at(version, ctx[2], now)
            view = desk.project(prices, factors, windows, result, codes, stable, now.timestamp())
            view["prior"] = desk.follow_prior(ctx[0], ctx[2], tail, prices, now.timestamp())
            # An in-place replacement must end browser observation even when mtime is preserved.
            tokens = [token for _, token in key[1]] + [version[1] if version else None, tail]
            view["revision"] = sha256(repr(tokens).encode()).hexdigest()[:16]
            result["desk"] = view
            if len(desk_input) > 3:
                try:
                    from app.strategy import desk_evidence
                    versions = desk_input[3]
                    if desk_evidence.versions(ctx[0], ctx[2]) == versions:
                        desk_evidence.enrich(view, prices, factors, groups, windows, ctx[2] if at else None,
                                             now, versions)
                        if desk_evidence.versions(ctx[0], ctx[2]) != versions:
                            for row in [*view["watch"].values(), *view["candidates"]]:
                                row.pop("evidence", None)
                except Exception:
                    log.debug("个人观察证据暂不可用", exc_info=True)
        except Exception:
            log.debug("个人盯盘层暂不可用", exc_info=True)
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


def board_focus(watch=None, *, shared=False):
    """Keep both page caches off the hub and replay. Share responses still require projection."""
    global _page, _share_page
    if shared and watch is not None:
        raise ValueError("A shared view cannot take a watch list")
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
            extra = None
            if watch is not None:
                try:
                    from app.strategy import intraday_desk as desk
                    codes = desk.scope(watch)
                    extra = (codes, desk.levels_version(ctx[0],ctx[2]) if codes else None,
                             desk.prior_version(ctx[0],ctx[2]))
                except Exception:
                    log.debug("个人盯盘输入暂不可用", exc_info=True)
                if extra:
                    try:
                        from app.strategy import desk_evidence
                        extra += (desk_evidence.versions(ctx[0], ctx[2]),)
                    except Exception:
                        log.debug("个人观察证据版本暂不可用", exc_info=True)
            page = _share_page if shared else _page
            if page and page[0] == ((ctx, _versions(*ctx[:3])), extra):
                cached = page[1]
                if (0 <= now.timestamp()-cached["stamp"] < 8 and now.timestamp()-cached["newest"] <= 15
                        and now.timestamp()-cached["oldest"] <= 300):
                    return cached
            body = _build(wire.selection({}), True, extra, stocks=not shared)
            stamp = body["sample_at_epoch"]
            result = dict(body["focus"], available=True, stamp=stamp,
                          as_of=datetime.fromtimestamp(stamp, SHANGHAI).strftime("%H:%M:%S"))
            if not result["total"]:
                # The old theme widget must not interpret missing membership as an empty ranking.
                result.update(available=False, price_only=True, reason="本周题材成分未核实，暂停题材排名")
            if shared:
                _share_page = ((_inputs[0], extra), result)
            else:
                _page = ((_inputs[0], extra), result)
            return result
    except Exception:
        if shared:
            _share_page = None
        else:
            _page = None
        log.debug("题材快照不可用", exc_info=True)
        return dict(available=False, reason="行情、交易日或本周成分未通过核验，暂停排名")
