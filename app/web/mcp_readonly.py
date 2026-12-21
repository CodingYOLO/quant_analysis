"""Authenticated V1 reads. Financial routes are opt-in per approved release."""
from __future__ import annotations

import math
import threading
import time
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from mcp_server.freshness import observation, session_evidence, tick_evidence
from mcp_server.p0_preview import SHANGHAI, batch_quotes, market_overview, source_status
from mcp_server.v1 import ENABLED, FACTORS, validate

_market_cache = (0.0, {})
_research_cache = (0.0, {})
_screen_cache = (None, 0.0, {})
_lock = threading.Lock()
_calendar_lock = threading.Lock()
_calendar_cache = (None, 0.0, (None, None))


def _session(now):
    global _calendar_cache
    from app.config import get_settings
    from mcp_server.factor_screen_preview import cached_session

    local = now.astimezone(SHANGHAI)
    key = (local.date(), local.hour >= 15)
    with _calendar_lock:
        if _calendar_cache[0] != key or time.monotonic() - _calendar_cache[1] >= 60:
            try:
                session = cached_session(get_settings().cache_dir, now)
            except (OSError, ValueError):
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
    return {"data_kind": "REAL", "source_detail": "Web feed metadata and cached calendar",
            **source_status(now=now, trade_day=trade_day,
                            running=hub.status()["running"], source=snap["source"],
                            snapshot_updated_at=snap["updated_at"],
                            fullpush_updated_at=snap["fullpush_at"]),
            **session_evidence(now, trade_day), "snapshot_symbol_count": snap["count"]}


def _valid(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def _cached(cache, ttl):
    started, body = cache
    if not body or time.monotonic() - started >= ttl:
        return None
    epoch = time.time()
    oldest = body["coverage"]["oldest_epoch"]
    if oldest is not None and not 0 <= epoch - oldest <= 300:
        return None
    status = _status()
    for key in ("market_state", "clock_phase", "freshness", "feed_running", "source"):
        if status.get(key) != body["status"].get(key):
            return None
    return {**body, "status": status}


def _sample(kind="breadth"):
    from app.strategy import realtime_hub as hub

    data, external = hub.snapshot().read_l1()
    now = time.time()
    checked_at = datetime.fromtimestamp(now, timezone.utc)
    rows = []
    total = mixed = 0
    for code, row in data.items():
        if not hub._is_a_stock(code):
            continue
        total += 1
        if code in external:
            mixed += 1
            continue
        if not tick_evidence(checked_at, row, kind=kind)["usable"]:
            continue
        if not _valid(row.get("pct_chg")):
            continue
        rows.append(row)
    times = [r["ts"] for r in rows]
    status = _status()
    coverage = {"snapshot_a_shares": total, "included": len(rows), "excluded_merged": mixed,
                "excluded_invalid_or_stale": total - mixed - len(rows),
                "oldest_epoch": min(times, default=None), "latest_epoch": max(times, default=None),
                "max_age_seconds": 300, "denominator": "Web snapshot, not a listing census"}
    issues = []
    if not rows:
        issues.append("no usable recent L1 rows")
    if mixed or total > len(rows):
        issues.append("partial snapshot coverage")
    if status.get("freshness") != "live":
        issues.append("feed or session unconfirmed, do not describe this sample as live")
    if status.get("clock_phase") in {"opening_auction", "pre_open"}:
        issues.append("indicative auction prices may not represent trades")
    return rows, {"data_kind": "REAL", "source": "Web Mushuju L1 only", "coverage": coverage,
                  "warnings": issues, "provisional": True,
                  "status": status, "available": bool(rows),
                  "sample_at_epoch": now, "live": bool(rows and status.get("freshness") == "live")}


def _market() -> dict:
    global _market_cache
    with _lock:
        cached = _cached(_market_cache, 5)
        if cached is not None:
            return cached
        rows, result = _sample()
        overview = market_overview(rows)
        overview.pop("active_flow_estimate")  # breadth scope does not grant flow access
        result["overview"] = overview
        _market_cache = time.monotonic(), result
        return result


def _research(concept=False) -> dict:
    global _research_cache
    from app.strategy import realtime_hub as hub
    from mcp_server.research_preview import summarize_market_research

    with _lock:
        cached = _cached(_research_cache, 10)
        if cached is not None and cached.get("concept_enabled") == concept:
            return cached
        rows, result = _sample("active_flow")
        # The existing history deque has no per-frame fallback provenance.
        summary = summarize_market_research(rows, hub._IND_MAP or {},
                                            (hub._CONCEPT_MAP or {}) if concept else {},
                                            [], now_epoch=result["sample_at_epoch"])
        groups = ("industry_strength", "industry_active_inflow", "industry_active_outflow",
                  "concept_strength", "concept_active_flow", "concept_active_outflow")
        allowed = ("industry", "concept", "avg_pct", "net_yi", "n")
        research = {key: [{k: r[k] for k in allowed if k in r} for r in summary[key]]
                    for key in groups if concept or key.startswith("industry")}
        if not hub._IND_MAP:
            result["warnings"].append("industry membership missing")
        if concept and not hub._CONCEPT_MAP:
            result["warnings"].append("concept membership missing")
        result["warnings"].append("membership effective date not supplied by Web memory")
        result.update(concept_enabled=concept, available=any(research.values()),
                      research={**research, "coverage": summary["coverage"],
                                "caliber": summary["caliber"],
                                "units": "net_yi: 100 million CNY estimate, avg_pct: percent",
                                "history": "snapshot only, persistence unknown"})
        _research_cache = time.monotonic(), result
        return result


def _quotes(codes: list[str], etf=False) -> dict:
    from app.strategy import realtime_hub as hub

    normalized = [c.strip().upper() for c in codes]
    def eligible(code):
        return hub._is_a_stock(code) or (etf and code in {"510300.SH", "159915.SZ", "588000.SH"})
    if not all(eligible(c) for c in normalized):
        raise HTTPException(422, "instrument outside batch scope")
    data, external = hub.snapshot().read_l1(normalized)
    batch = batch_quotes(normalized, lambda code: None if code in external else data.get(code))
    now = time.time()
    for item in batch["rows"]:
        q = item["quote"] or {}
        ts = q.get("ts")
        item["time_evidence"] = tick_evidence(datetime.fromtimestamp(now, timezone.utc), q)
        if not item["time_evidence"]["usable"]:
            item.update(quote=None, available=False, reason="missing, merged, invalid or stale")
            continue
        item["quote"] = {k: v for k, v in q.items() if k in ("price", "prev_close", "pct_chg", "ts")
                         and _valid(v)}
        item["quote_time_utc"] = datetime.fromtimestamp(ts, timezone.utc).isoformat()
        item["age_seconds"] = round(now - ts, 2)
    status = _status()
    return {"data_kind": "REAL", "source": "Web Mushuju L1 only", "status": status,
            "provisional": True, "live": status.get("freshness") == "live" and any(
                item["available"] for item in batch["rows"]),
            "units": "CNY per share or fund unit, unadjusted, change in percent", **batch}


def _screen(keys, industry, concept, limit):
    global _screen_cache
    from app.config import get_settings
    from app.strategy import realtime_hub as hub
    from mcp_server.factor_screen_preview import load_existing_factor_cache, screen_factor_frame

    now = datetime.now(SHANGHAI)
    opened, required = _session(now)
    base = {"data_kind": "REAL", "source": "Web v45 closed daily cache", "live": False,
            "trade_day_confirmed": opened, "required_day": required,
            "query_time_shanghai": now.isoformat(timespec="seconds")}
    if not required:
        return {**base, "available": False, "reason": "closed session not confirmed"}
    root = get_settings().cache_dir
    files = [root / "factor_table" / f"{required}_v45.parquet",
             root / "tushare_daily" / f"{required}.parquet"]
    def fingerprint():
        return tuple((st.st_ino, st.st_mtime_ns, st.st_size) for st in (p.stat() for p in files))

    try:
        signature = fingerprint()
    except OSError:
        return {**base, "available": False, "reason": "target partition absent or generation failed"}
    key = (now.date(), required, signature, tuple(sorted(keys)), industry, concept, limit)
    with _lock:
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
        if signature != fingerprint():
            return {**base, "available": False, "reason": "cache changed during read"}
        _screen_cache = key, time.monotonic(), result
        return result


def make_router(auth: Callable, *, features=ENABLED) -> APIRouter:
    scopes = validate(features)
    slots = threading.BoundedSemaphore(2)
    last_screen = [0.0]
    rate_lock = threading.Lock()

    def require_configured_auth(user: str = Depends(auth)) -> str:
        if user == "anonymous":
            raise HTTPException(status_code=503, detail="MCP requires configured authentication")
        return user

    async def read(fn, *args):
        if not slots.acquire(blocking=False):
            raise HTTPException(429, "MCP busy")
        try:
            return await run_in_threadpool(fn, *args)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, OverflowError):
            if fn is _screen:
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
        async def market() -> dict:
            return await read(_market)

    if "research" in scopes:
        @router.get("/research")
        async def research() -> dict:
            return await read(_research, "concept" in scopes)

    if "quotes" in scopes:
        @router.get("/quotes")
        async def quotes(codes: list[str] = Query(default=[])) -> dict:
            from mcp_server.p0_preview import CODE
            symbols = [c.strip().upper() for c in codes]
            if (not 1 <= len(symbols) <= 8 or len(set(symbols)) != len(symbols)
                    or any(not c.isascii() or not CODE.fullmatch(c) for c in symbols)):
                raise HTTPException(422, "invalid batch")
            return await read(_quotes, symbols, "etf" in scopes)

    if "screen" in scopes:
        @router.get("/screen")
        async def screen(mode: str = "factor", keys: list[str] = Query(default=[]),
                         industry: str = "", concept: str = "",
                         limit: int = Query(8, ge=1, le=10)) -> dict:
            if (mode != "factor" or not 1 <= len(keys) <= 6 or len(set(keys)) != len(keys)
                    or not set(keys).issubset(FACTORS) or max(len(industry), len(concept)) > 40
                    or (concept and ("concept" not in scopes or industry))):
                raise HTTPException(422, "invalid screen request")
            with rate_lock:
                if last_screen[0] and time.monotonic() - last_screen[0] < 2:
                    raise HTTPException(429, "wait two seconds before screening again")
                last_screen[0] = time.monotonic()
            return await read(_screen, keys, industry, concept, limit)

    return router
