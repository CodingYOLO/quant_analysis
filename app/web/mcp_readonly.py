"""Authenticated V1 reads. Financial routes are opt-in per approved release."""
from __future__ import annotations

import hashlib
import math
import os
import stat
import threading
import time
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from mcp_server.freshness import observation, session_evidence, tick_evidence
from mcp_server.p0_preview import CODE, SHANGHAI, batch_quotes, market_overview, source_status
from mcp_server.v1 import ENABLED, FACTORS, RULES, screen_view, validate

_WEB_KIND = "REAL"  # tests inject MOCK only in an isolated interpreter
# Empty even when the original market route is enabled. Set a reviewed ceiling
# only in a separate website release copy. Mac/client approval is independent.
BATCH_MAX: frozenset[str] = frozenset()
_market_cache = (0.0, {})
_research_cache = (0.0, {})
_screen_cache = (None, 0.0, {})
_lock = threading.Lock()
_calendar_lock = threading.Lock()
_calendar_cache = (None, 0.0, (None, None))


def _cache_dir():
    # get_settings() performs mkdir and proxy setup on a cold start. The
    # running site has already initialized this cache before authenticated reads.
    from app.config import get_settings

    if hasattr(get_settings, "cache_info") and get_settings.cache_info().currsize == 0:
        raise RuntimeError("Web settings not initialized")
    return get_settings().cache_dir


def _session(now):
    global _calendar_cache
    from mcp_server.factor_screen_preview import cached_session

    local = now.astimezone(SHANGHAI)
    key = (local.date(), local.hour >= 15)
    with _calendar_lock:
        if _calendar_cache[0] != key or time.monotonic() - _calendar_cache[1] >= 60:
            try:
                session = cached_session(_cache_dir(), now)
            except (OSError, ValueError, RuntimeError):
                session = (None, None)
            _calendar_cache = key, time.monotonic(), session
        return _calendar_cache[2]


def _status() -> dict:
    from app.strategy import realtime_hub as hub
    from app.strategy.trade_calendar import cached_trading_day

    now = datetime.now(timezone.utc)
    date = now.astimezone(SHANGHAI).strftime("%Y%m%d")
    trade_day = cached_trading_day(date)
    if trade_day is None:
        trade_day = _session(now)[0]
    snap = hub.snapshot().read_status()
    return {"data_kind": _WEB_KIND, "source_detail": "Web feed metadata and cached calendar",
            **source_status(now=now, trade_day=trade_day,
                            running=hub.status()["running"], source=snap["source"],
                            snapshot_updated_at=snap["updated_at"],
                            fullpush_updated_at=snap["fullpush_at"]),
            **session_evidence(now, trade_day), "snapshot_symbol_count": snap["count"]}


def _valid(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def _sample_status():
    # Never forward the full status document or include account-specific metadata.
    status = _status()
    return {key: status[key] for key in (
        "data_kind", "market_state", "clock_phase", "trade_day_confirmed",
        "query_time_shanghai", "freshness", "feed_running", "source", "closure",
        "fullpush_updated_at_utc") if key in status}


def _cached(cache, ttl):
    started, body = cache
    if not body or time.monotonic() - started >= ttl:
        return None
    epoch = time.time()
    oldest = body["coverage"]["oldest_epoch"]
    if oldest is not None and not 0 <= epoch - oldest <= 300:
        return None
    if datetime.fromtimestamp(epoch, SHANGHAI).date() != datetime.fromtimestamp(
            body["sample_at_epoch"], SHANGHAI).date():
        return None
    latest = body["coverage"]["latest_epoch"]
    if body["live"] and latest is not None and epoch - latest > 15:
        return None
    status = _sample_status()
    for key in ("market_state", "clock_phase", "freshness", "feed_running", "source", "data_kind"):
        if status.get(key) != body["status"].get(key):
            return None
    return {**body, "status": status}


def _sample(kind="breadth"):
    from app.strategy import realtime_hub as hub

    data, external = hub.snapshot().read_l1()
    now = time.time()
    checked_at = datetime.fromtimestamp(now, timezone.utc)
    rows = []
    status = _sample_status()
    day = checked_at.astimezone(SHANGHAI).date()
    total = mixed = halted = invalid = aged = unknown_volume = 0
    for code, row in data.items():
        if not isinstance(code, str) or not code.isascii() or not CODE.fullmatch(code) or not hub._is_a_stock(code):
            continue
        total += 1
        if code in external:
            mixed += 1
            continue
        if not isinstance(row, dict) or row.get("ts_code", code) != code:
            invalid += 1
            continue
        # No exchange suspension flag in the current parser. A zero volume
        # may also be an unmatched indicative price. Do not count it as flat.
        vol = row.get("vol")
        if row.get("suspended") or (_valid(vol) and vol == 0):
            halted += 1
            continue
        if (not _valid(row.get("pct_chg")) or row["pct_chg"] <= -100
                or (vol is not None and (not _valid(vol) or vol < 0))):
            invalid += 1
            continue
        evidence = tick_evidence(checked_at, row, kind=kind)
        if not evidence["usable"]:
            if evidence["state"] == "stale":
                aged += 1
            else:
                invalid += 1
            continue
        if datetime.fromtimestamp(row["ts"], SHANGHAI).date() != day:
            aged += 1
            continue
        if status.get("trade_day_confirmed") is False:
            invalid += 1
            continue
        unknown_volume += vol is None
        rows.append(row)
    times = [r["ts"] for r in rows]
    coverage = {"snapshot_a_shares": total, "included": len(rows), "excluded_merged": mixed,
                "coverage_ratio": round(len(rows) / total, 6) if total else None,
                "excluded_invalid_or_stale": invalid + aged, "excluded_stale": aged,
                "excluded_halted_or_no_trade": halted, "volume_unknown": unknown_volume,
                "oldest_epoch": min(times, default=None), "latest_epoch": max(times, default=None),
                "max_age_seconds": 300, "denominator": "Web snapshot, not a listing census"}
    issues = []
    if not rows:
        issues.append("no usable recent L1 rows")
    if mixed or total > len(rows):
        issues.append("partial snapshot coverage")
    if unknown_volume:
        issues.append("volume missing on some rows; suspension status uncertain")
    if halted:
        issues.append("explicit suspensions or zero volume excluded; no complete suspension list")
    if times and now - max(times) > 15:
        issues.append("newest included tick is delayed over 15 seconds")
    if status.get("freshness") != "live":
        issues.append("feed or session unconfirmed, do not describe this sample as live")
    if status.get("clock_phase") in {"opening_auction", "pre_open"}:
        issues.append("indicative auction prices may not represent trades")
    live = bool(rows and status.get("freshness") == "live" and now - max(times) <= 15)
    mock = status.get("data_kind", _WEB_KIND) == "MOCK"
    return rows, {"data_kind": "MOCK" if mock else "REAL",
                  "source": "MOCK memory" if mock else "Web Mushuju L1 only", "coverage": coverage,
                  "trade_date": day.isoformat() if status.get("trade_day_confirmed") is True else None,
                  "quality": "missing" if not rows else "partial" if total > len(rows) or unknown_volume else "snapshot",
                  "timeliness": "missing" if not rows else "live" if live else "recent_unverified",
                  "warnings": issues, "provisional": True,
                  "status": status, "available": bool(rows),
                  "sample_at_epoch": now, "live": live}


def _market() -> dict:
    global _market_cache
    with _lock:
        cached = _cached(_market_cache, 5)
        if cached is not None:
            return cached
        rows, result = _sample()
        result["overview"] = market_overview(rows, breadth_only=True)
        _market_cache = time.monotonic(), result
        return result


def _research(scopes=frozenset({"research"})) -> dict:
    global _research_cache
    from app.strategy import realtime_hub as hub
    from mcp_server.research_preview import scoped_rankings

    enabled = sorted(set(scopes) & {"research", "concept", "flow", "weakest"})
    with _lock:
        cached = _cached(_research_cache, 10)
        if cached is not None and cached["sector_scopes"] == enabled:
            return cached
        rows, result = _sample("sector")
        industries = (hub._IND_MAP or {}) if "research" in scopes else None
        concepts = (hub._CONCEPT_MAP or {}) if "concept" in scopes else None
        # No per-frame origin in the production history. Never infer continuous flow.
        summary = scoped_rankings(rows, industries, concepts, now_epoch=result["sample_at_epoch"],
                                  flow="flow" in scopes, weakest="weakest" in scopes)
        for key, mapping in (("industry", industries), ("concept", concepts)):
            if mapping is not None and not mapping:
                result["warnings"].append(key + " membership missing")
        result["warnings"].append("membership effective date not supplied by Web memory")
        if "flow" in scopes and summary["coverage"]["valid_flow_rows"] < len(rows):
            result["warnings"].append("partial active-flow coverage")
        result.update(sector_scopes=enabled, research=summary,
                      available=bool(summary.get("industry_strength") or summary.get("concept_strength")))
        _research_cache = time.monotonic(), result
        return result


def _eligible_quotes(codes, etf):
    from app.strategy import realtime_hub as hub

    return all(hub._is_a_stock(c) or (etf and c in {"510300.SH", "159915.SZ", "588000.SH"})
               for c in codes)


def _quotes(codes: list[str], etf=False) -> dict:
    from app.strategy import realtime_hub as hub

    normalized = [c.strip().upper() for c in codes]
    if not _eligible_quotes(normalized, etf):
        raise HTTPException(422, "instrument outside batch scope")
    data, external = hub.snapshot().read_l1(normalized)
    def eligible(code):
        row = data.get(code)
        if (code in external or not isinstance(row, dict) or row.get("ts_code", code) != code
                or row.get("suspended") or ("vol" in row and (not _valid(row["vol"]) or row["vol"] <= 0))):
            return None
        return row

    batch = batch_quotes(normalized, eligible)
    now = time.time()
    for item in batch["rows"]:
        q = item["quote"] or {}
        ts = q.get("ts")
        item["time_evidence"] = tick_evidence(datetime.fromtimestamp(now, timezone.utc), q)
        if (not item["time_evidence"]["usable"]
                or datetime.fromtimestamp(ts, SHANGHAI).date() != datetime.fromtimestamp(now, SHANGHAI).date()
                or not _valid(q.get("pct_chg"))):
            item.update(quote=None, available=False, reason="missing, merged, invalid or stale")
            continue
        item["quote"] = {k: v for k, v in q.items() if k in ("price", "prev_close", "pct_chg", "ts")
                         and _valid(v)}
        item["quote_time_utc"] = datetime.fromtimestamp(ts, timezone.utc).isoformat()
        item["age_seconds"] = round(now - ts, 2)
    status = _sample_status()
    if status.get("trade_day_confirmed") is False:
        for item in batch["rows"]:
            item.update(quote=None, available=False, reason="non-trading day")
    valid_count = sum(item["available"] for item in batch["rows"])
    return {"data_kind": status.get("data_kind", _WEB_KIND), "source": "Web L1; merged fallback excluded",
            "status": status, "included": valid_count, "coverage_ratio": valid_count / len(normalized),
            "trade_date": datetime.fromtimestamp(now, SHANGHAI).date().isoformat()
            if status.get("trade_day_confirmed") else None,
            "provisional": True, "live": status.get("freshness") == "live" and any(
                item["available"] for item in batch["rows"]),
            "units": "CNY per share or fund unit, unadjusted, change in percent", **batch}


def _metadata(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _partition_signature(path):
    """A writer can reuse an inode, length and mtime. Check bounded contents too."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= 32 * 1024**2:
            raise ValueError("invalid cache partition")
        digest = hashlib.sha256()
        remaining = before.st_size
        while remaining:
            block = source.read(min(remaining, 256 * 1024))
            if not block:
                raise ValueError("truncated cache partition")
            digest.update(block)
            remaining -= len(block)
        if _metadata(before) != _metadata(os.fstat(fd)):
            raise ValueError("cache partition changed")
    return _metadata(before), digest.digest()


def _screen_signature(files):
    signatures = tuple(_partition_signature(p) for p in files)
    # Detect replacement of the first file while fingerprinting the second.
    if any(_metadata(path.lstat()) != sig[0] for path, sig in zip(files, signatures)):
        raise ValueError("cache pair changed")
    return signatures


def _screen(keys, industry, concept, limit):
    global _screen_cache
    from app.strategy import realtime_hub as hub
    from mcp_server.factor_screen_preview import load_existing_factor_cache, screen_factor_frame

    now = datetime.now(SHANGHAI)
    opened, required = _session(now)
    base = {"data_kind": _WEB_KIND, "source": "Web v45 closed daily cache", "live": False,
            "trade_day_confirmed": opened, "required_day": required,
            "query_time_shanghai": now.isoformat(timespec="seconds")}
    if not required:
        return {**base, "available": False, "reason": "closed session not confirmed"}
    root = _cache_dir()
    files = [root / "factor_table" / f"{required}_v45.parquet",
             root / "tushare_daily" / f"{required}.parquet"]
    with _lock:
        try:
            signature = _screen_signature(files)
        except (OSError, ValueError):
            return {**base, "available": False, "reason": "target partition absent or generation failed"}
        key = (now.date(), required, signature, tuple(sorted(keys)), industry, concept, limit)
        if _screen_cache[0] == key and time.monotonic() - _screen_cache[1] < 30:
            return {**_screen_cache[2], **base, "cached": True}
        members = (hub._CONCEPT_MAP or {}).get(concept) if concept else None
        if concept and not members:
            return {**base, "available": False, "reason": "missing concept membership"}
        frame, meta = load_existing_factor_cache(root,
            as_of_date=now.strftime("%Y%m%d"), selected_keys=keys, required_day=required)
        if frame is None or datetime.fromisoformat(meta["modified_at_shanghai"]) > now:
            return {**base, "available": False, "cache": meta, "reason": "cache not usable"}
        screen = screen_factor_frame(frame, [], factor_date=meta["factor_date"], now_epoch=now.timestamp(),
                                     mode="factor", selected_keys=keys, industry=industry,
                                     members=set(members) if concept else None, limit=limit)
        evidence = observation("screen", now=now, required_day=required,
                               actual_day=meta["factor_date"].replace("-", ""))
        result = {**base, "available": screen["available"], "cache": meta, "time_evidence": evidence,
                  "concept": concept or None, "screen": screen}
        if signature != _screen_signature(files):
            return {**base, "available": False, "reason": "cache changed during read"}
        _screen_cache = key, time.monotonic(), result
        return result


def _compare_reference(row, quote, now):
    """Observe against the frozen MA20 only. Never infer an adjusted live MA."""
    if (not quote or not tick_evidence(now, quote)["usable"]
            or datetime.fromtimestamp(quote["ts"], SHANGHAI).date() != now.date()
            or str(quote.get("name", "")).upper().startswith(("XD", "XR", "DR"))
            or quote.get("suspended") or not _valid(quote.get("vol")) or quote["vol"] <= 0):
        return {"state": "unknown", "reason": "missing, mixed, stale, suspended or ex-rights"}
    anchor, close = row["ma20"], row["factor_close"]
    if (not _valid(anchor) or anchor <= 0 or not _valid(close)
            or not math.isclose(close, quote["prev_close"], abs_tol=.0001)):
        return {"state": "unknown", "reason": "missing MA20 or inconsistent reference price"}
    price = quote["price"]
    return {"state": ("crossed_below" if close >= anchor > price else
                      "reclaimed" if close < anchor <= price else
                      "above_or_equal" if price >= anchor else "below"),
            "near_reference": -1.5 <= (price / anchor - 1) * 100 <= 3,
            "quote_at_shanghai": datetime.fromtimestamp(quote["ts"], SHANGHAI).isoformat(),
            "provisional": True}


def _screen_response(keys, industry, concept, limit, view, changes):
    result = _screen(keys, industry, concept, limit)
    # Never mutate cached full results or let intraday observations enter that cache.
    base = {k: result[k] for k in ("data_kind", "source", "live", "trade_day_confirmed",
            "required_day", "query_time_shanghai", "available", "reason", "time_evidence") if k in result}
    base.update(scope="screen", view=view, changes=changes)
    if not result.get("available"):
        base["reason"] = result.get("reason", "screen unavailable")
        return base
    original = result["screen"]
    base["generated_at_shanghai"] = result["cache"]["modified_at_shanghai"]
    summary = {k: original[k] for k in ("factor_date", "factor_version", "coverage", "notice")}
    base["screen"] = summary
    if view == "count":
        return base
    rows = original["rows"]
    if view == "candidates":
        rows = [{"ts_code": r["ts_code"]} for r in rows]
    else:
        summary["caliber"] = original["caliber"]
    summary["rows"] = [{**r, "matched": [RULES[k] for k in keys]} for r in rows]
    summary["record_count"] = len(rows)
    if changes and rows:
        from app.strategy import realtime_hub as hub

        status = _sample_status()
        now = datetime.now(SHANGHAI)
        base["reference"] = "previous closed unadjusted MA20; not a recalculated intraday indicator"
        if (status.get("freshness") != "live" or status.get("market_state") not in
                {"continuous_am", "continuous_pm"} or base["required_day"] >= now.strftime("%Y%m%d")
                or base["trade_day_confirmed"] is not True
                or base["query_time_shanghai"][:10] != now.date().isoformat()):
            base["changes_unavailable"] = "requires continuous trading and verified prior close"
        else:
            quotes, external = hub.snapshot().read_l1([r["ts_code"] for r in rows])
            for r, source in zip(summary["rows"], original["rows"]):
                code = source["ts_code"]
                r["observation"] = _compare_reference(source, None if code in external else quotes.get(code), now)
    return base


def _market_with_archive():
    from mcp_server.close_breadth import read_close

    now = datetime.now(SHANGHAI)
    if now.weekday() < 5 and (now.hour, now.minute) >= (15, 2) and _session(now)[0] is True:
        # The original live cache must not be used for an archive response.
        with _lock:
            return read_close(_cache_dir(), now=now, mock=_WEB_KIND == "MOCK")
    return _market()


def _closed_read(scopes):
    from mcp_server.closed_research import read_research
    from mcp_server.factor_screen_preview import cached_session

    with _lock:
        root = _cache_dir()
        now = datetime.now(SHANGHAI)
        body = read_research(root, scopes, now=now, mock=_WEB_KIND == "MOCK")
        after = datetime.now(SHANGHAI)
        if after.date() != now.date() or cached_session(root, after) != (body["today_open"], body["required_day"]):
            raise ValueError("Session changed while reading")
        return body


_daily_slot = threading.BoundedSemaphore(1)


def _daily_read(code, scopes):
    from mcp_server.daily_research import read_daily
    from mcp_server.factor_screen_preview import cached_session

    if not _daily_slot.acquire(blocking=False):
        raise HTTPException(429, "Daily cache busy")
    try:
        cache = _cache_dir()
        now = datetime.now(SHANGHAI)
        body = read_daily(cache, code, scopes, now=now, mock=_WEB_KIND == "MOCK")
        after = datetime.now(SHANGHAI)
        if now.date() != after.date() or cached_session(cache, after) != (body["today_open"], body["required_day"]):
            raise ValueError("Session changed while reading")
        return body
    finally:
        _daily_slot.release()


def make_router(auth: Callable, *, features=ENABLED, batch_max=BATCH_MAX) -> APIRouter:
    scopes = validate(features)
    ceiling = frozenset(batch_max)
    if ceiling:
        from mcp_server import batch_policy
        batch_policy.checked(ceiling)
        if scopes != {"market"}:
            raise ValueError("The second batch requires the market-only baseline")
    registered = scopes | ceiling

    def active():
        return scopes | batch_policy.current(ceiling) if ceiling else scopes

    async def guarded(selected, fn, *args):
        result = await read(fn, *args)
        if ceiling and selected != active():
            raise HTTPException(503, "Release policy changed during read")
        return result

    slots = threading.BoundedSemaphore(2)
    last_screen = [0.0]
    rate_lock = threading.Lock()
    last_read = {}

    def throttle(name, interval=1.0):
        with rate_lock:
            now = time.monotonic()
            if name in last_read and now - last_read[name] < interval:
                raise HTTPException(429, "MCP read rate exceeded")
            last_read[name] = now

    def require_configured_auth(user: str = Depends(auth)) -> str:
        if not user or user == "anonymous":
            raise HTTPException(status_code=503, detail="MCP requires configured authentication")
        return user

    async def read(fn, *args):
        if not slots.acquire(blocking=False):
            raise HTTPException(429, "MCP busy")
        try:
            return await run_in_threadpool(fn, *args)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, OverflowError):
            if fn is _screen_response:
                raise HTTPException(503, "Factor or daily cache incomplete, corrupt or unreadable") from None
            raise HTTPException(503, "MCP data unavailable") from None
        finally:
            slots.release()

    router = APIRouter(prefix="/api/mcp", dependencies=[Depends(require_configured_auth)])

    @router.get("/status")
    async def status() -> dict:
        return await read(_status)

    if "market" in scopes:
        @router.get("/market")
        async def market(request: Request) -> dict:
            selected = active()
            if request.query_params.multi_items() == [("view", "last_close")]:
                if "last_breadth" not in selected:
                    raise HTTPException(403, "Closed session scope disabled")
                throttle("market")
                return await guarded(selected, _closed_read, {"last_breadth"})
            if request.query_params:
                raise HTTPException(422, "market accepts no parameters")
            throttle("market")
            return await guarded(selected, _market_with_archive if "archive" in selected else _market)

    if registered & {"research", "concept", "close_industry", "close_concept"}:
        @router.get("/research")
        async def research(request: Request, scope: list[str] = Query(default=[])) -> dict:
            selected = active()
            if set(scope) & {"close_industry", "close_concept", "close_flow"}:
                closed = frozenset(scope)
                if (len(scope) != len(closed) or set(request.query_params) != {"scope"}
                        or not closed <= {"close_industry", "close_concept", "close_flow", "weakest"}
                        or ("close_flow" in closed and "close_industry" not in closed)):
                    raise HTTPException(422, "invalid close selection")
                if not closed <= selected:
                    raise HTTPException(403, "Close scope disabled")
                throttle("research", 2)
                return await guarded(selected, _closed_read, closed)
            if not selected & {"research", "concept"}:
                raise HTTPException(404, "Not Found")
            if set(request.query_params) - {"scope"}:
                raise HTTPException(422, "unexpected research parameter")
            requested = frozenset(scope) if scope else selected - {"weakest"}
            if scope and (len(scope) != len(requested) or not requested <= {"research", "concept", "flow", "weakest"}
                          or not requested & {"research", "concept"}):
                raise HTTPException(422, "invalid research scope")
            if not requested <= selected:
                raise HTTPException(403, "research scope disabled")
            throttle("research")
            return await guarded(selected, _research, requested)

    if registered & {"daily_bars", "daily_indicators"}:
        @router.get("/technical")
        async def technical(request: Request, code: str, scope: list[str] = Query(default=[])) -> dict:
            selected = active()
            requested = frozenset(scope)
            if (set(request.query_params) != {"code","scope"} or len(request.query_params.getlist("code")) != 1
                    or not requested or len(scope) != len(requested)
                    or not requested <= {"daily_bars","daily_indicators"}
                    or not code.isascii() or not CODE.fullmatch(code) or not _eligible_quotes([code],False)):
                raise HTTPException(422, "invalid daily selection")
            if not requested <= selected:
                raise HTTPException(403, "Daily scope disabled")
            throttle("technical", 10)
            return await guarded(selected, _daily_read, code, requested)

    if "quotes" in registered:
        @router.get("/quotes")
        async def quotes(request: Request, codes: list[str] = Query(default=[])) -> dict:
            selected = active()
            if "quotes" not in selected:
                raise HTTPException(404, "Not Found")
            if set(request.query_params) - {"codes"}:
                raise HTTPException(422, "unexpected quotes parameter")
            symbols = [c.strip().upper() for c in codes]
            if (not 1 <= len(symbols) <= 8 or len(set(symbols)) != len(symbols)
                    or any(not c.isascii() or not CODE.fullmatch(c) for c in symbols)
                    or not _eligible_quotes(symbols, "etf" in selected)):
                raise HTTPException(422, "invalid batch")
            throttle("quotes")
            return await guarded(selected, _quotes, symbols, "etf" in selected)

    if screen_view(registered):
        @router.get("/screen")
        async def screen(request: Request, mode: str = "factor", keys: list[str] = Query(default=[]),
                         industry: str = "", concept: str = "",
                         limit: int = Query(8, ge=1, le=10), view: str = "detail",
                         changes: bool = False) -> dict:
            selected = active()
            if not screen_view(selected):
                raise HTTPException(404, "Not Found")
            params = request.query_params
            if (set(params) - {"mode", "keys", "industry", "concept", "limit", "view", "changes"}
                    or any(len(params.getlist(k)) != 1 for k in set(params) - {"keys"})):
                raise HTTPException(422, "unexpected screen parameter")
            if ceiling:
                # Higher disclosure always requires explicit opt-in at both ends.
                if (view not in {"count", "candidates"} or "screen_" + view not in selected
                        or (changes and (view != "candidates" or "screen_changes" not in selected))):
                    raise HTTPException(403, "screen disclosure scope disabled")
                if view == "candidates" and limit > 5:
                    raise HTTPException(422, "at most five candidates")
            elif view != screen_view(selected) or changes != ("screen_changes" in selected):
                raise HTTPException(403, "screen disclosure scope disabled")
            if ceiling and (industry or concept):
                raise HTTPException(403, "Batch count is market-wide only")
            if (mode != "factor" or not 1 <= len(keys) <= 6 or len(set(keys)) != len(keys)
                    or not set(keys).issubset(FACTORS) or max(len(industry), len(concept)) > 40
                    or (concept and ("concept" not in selected or industry))):
                raise HTTPException(422, "invalid screen request")
            with rate_lock:
                if last_screen[0] and time.monotonic() - last_screen[0] < 2:
                    raise HTTPException(429, "wait two seconds before screening again")
                last_screen[0] = time.monotonic()
            return await guarded(selected, _screen_response, keys, industry, concept, limit, view, changes)

    return router
