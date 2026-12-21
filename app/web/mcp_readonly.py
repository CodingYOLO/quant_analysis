"""Bounded read-only MCP Web endpoints. Registered locally; deploy only after approval."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from mcp_server.p0_preview import (
    batch_quotes, intraday_history, market_overview, sector_active_flow,
    source_status,
)


_CACHE_SECONDS = 5.0
_lock = threading.Lock()
_market_cache: tuple[float, dict] = (0.0, {})
_research_lock = threading.Lock()
_research_cache: tuple[float, dict] = (0.0, {})
_screen_lock = threading.Lock()
_screen_cache: tuple[tuple | None, float, dict] = (None, 0.0, {})


def _status() -> dict:
    from app.strategy import realtime_hub as hub
    from app.strategy.trade_calendar import cached_trading_day

    now = datetime.now(timezone.utc)
    date = now.astimezone(__import__("zoneinfo").ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d")
    snap = hub.snapshot().read_status()
    return {"data_kind": "REAL", "source_detail": "existing Web memory; no provider call",
            **source_status(now=now, trade_day=cached_trading_day(date),
                            running=hub.status()["running"], source=snap["source"],
                            snapshot_updated_at=snap["updated_at"],
                            fullpush_updated_at=snap["fullpush_at"]),
            "snapshot_symbol_count": snap["count"]}


def _market() -> dict:
    """At most one all-market copy per five seconds, serialized across callers."""
    global _market_cache
    with _lock:
        if time.monotonic() - _market_cache[0] < _CACHE_SECONDS:
            return _market_cache[1]
        from app.strategy import realtime_hub as hub
        frame = hub.snapshot().to_df()
        if not frame.empty:
            frame = frame[frame["ts_code"].map(hub._is_a_stock)]
        rows = frame.to_dict("records") if not frame.empty else []
        overview = market_overview(rows)
        industry_map = hub._IND_MAP or {}  # read populated cache only; never call _industry_map()
        industry = sector_active_flow(rows, industry_map)
        concept_map = hub._CONCEPT_MAP or {}  # no concept_map() call: it can cold-fetch
        concepts = None
        if concept_map:
            from app.strategy.realtime_fund import concept_flow_ranking
            ranked = concept_flow_ranking(rows, concept_map, top=10)
            concepts = [{key: row[key] for key in ("concept", "net_yi", "avg_pct", "n")}
                        for row in ranked]
        result = {"data_kind": "REAL", "source": "existing Web in-memory snapshot",
                  "status": _status(), "overview": overview, "industry_active_flow": industry,
                  "concept_active_flow": concepts,
                  "concept_note": ("cached concept membership only; L1 active-flow estimate, not official main-fund flow"
                                   if concepts is not None else "concept membership cache not loaded; no provider request made")}
        _market_cache = (time.monotonic(), result)
        return result


def _history(kind: str, minutes: int, names: list[str], limit: int) -> dict:
    from app.strategy import realtime_hub as hub
    if kind == "industry":
        entries = list(hub._SECTOR_HISTORY)
    elif kind == "breadth":
        entries = list(hub._BREADTH_HISTORY)
        names = ["up", "down", "limit_up", "limit_down"]
    else:
        raise ValueError("unknown history kind")
    return {"data_kind": "REAL", "source": "existing Web process sampled deque",
            "kind": kind, **intraday_history(entries, now=datetime.now(timezone.utc),
                                           minutes=minutes, names=names, limit=limit)}


def _quotes(codes: list[str]) -> dict:
    from app.strategy import realtime_hub as hub
    return {"data_kind": "REAL", "source": "existing Web in-memory snapshot",
            **batch_quotes(codes, hub.snapshot().get)}


def _research() -> dict:
    """Bounded website ranking reuse, with one snapshot copy per ten seconds."""
    global _research_cache
    with _research_lock:
        if time.monotonic() - _research_cache[0] < 10.0:
            return _research_cache[1]
        from app.strategy import realtime_hub as hub
        from mcp_server.research_preview import summarize_market_research
        frame = hub.stock_df()  # existing in-memory A-share filter; no provider call
        rows = frame.to_dict("records") if not frame.empty else []
        result = {"data_kind": "REAL", "source": "existing Web process memory",
                  "status": _status(),
                  "research": summarize_market_research(
                      rows, hub._IND_MAP or {}, hub._CONCEPT_MAP or {},
                      list(hub._SECTOR_HISTORY), now_epoch=time.time())}
        _research_cache = (time.monotonic(), result)
        return result


def _screen(mode: str, keys: list[str], industry: str, concept: str, limit: int) -> dict:
    """Read an existing v45 factor file only; never build, fetch or log screens."""
    global _screen_cache
    from zoneinfo import ZoneInfo
    from app.config import get_settings
    from app.strategy import realtime_hub as hub
    from mcp_server.factor_screen_preview import load_existing_factor_cache, screen_factor_frame

    today = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d")
    cache_key = (today, mode, tuple(keys), industry, concept, limit)
    with _screen_lock:
        if _screen_cache[0] == cache_key and time.monotonic() - _screen_cache[1] < 30:
            return _screen_cache[2]
        frame, cache_meta = load_existing_factor_cache(
            get_settings().cache_dir, as_of_date=today, selected_keys=keys)
        if frame is None:
            result = {"data_kind": "REAL", "available": False, "cache": cache_meta}
        else:
            concept_map = hub._CONCEPT_MAP or {}  # no concept_map() cold fetch
            if concept and concept not in concept_map:
                result = {"data_kind": "REAL", "available": False,
                          "reason": "concept membership is not present in the loaded cache"}
            else:
                live_rows = hub.stock_df().to_dict("records") if mode == "pullback" else []
                result = {"data_kind": "REAL", "source": "existing versioned factor cache and Web memory",
                          "cache": cache_meta,
                          "screen": screen_factor_frame(
                              frame, live_rows, factor_date=cache_meta["factor_date"],
                              now_epoch=time.time(), mode=mode, selected_keys=keys,
                              industry=industry, members=set(concept_map[concept]) if concept else None,
                              limit=limit)}
        _screen_cache = (cache_key, time.monotonic(), result)
        return result


def make_router(auth: Callable, *, enable_data_routes: bool = False) -> APIRouter:
    """Register status by default; quote and aggregate routes need explicit approval."""
    def require_configured_auth(user: str = Depends(auth)) -> str:
        if user == "anonymous":
            raise HTTPException(status_code=503, detail="MCP read access requires configured Web authentication")
        return user

    router = APIRouter(prefix="/api/mcp", dependencies=[Depends(require_configured_auth)])

    @router.get("/status")
    async def status() -> dict:
        return await run_in_threadpool(_status)

    if not enable_data_routes:
        return router

    @router.get("/market")
    async def market() -> dict:
        return await run_in_threadpool(_market)

    @router.get("/history")
    async def history(kind: str, minutes: int = Query(15, ge=1, le=60),
                      names: list[str] = Query(default=[]), limit: int = Query(64, ge=1, le=64)) -> dict:
        if kind not in ("industry", "breadth") or len(names) > 5:
            raise HTTPException(status_code=422, detail="invalid history selection")
        try:
            return await run_in_threadpool(_history, kind, minutes, names, limit)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/quotes")
    async def quotes(codes: list[str] = Query(default=[])) -> dict:
        try:
            if len(codes) > 8:
                raise ValueError("batch size must be 1..8")
            return await run_in_threadpool(_quotes, codes)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/research")
    async def research() -> dict:
        return await run_in_threadpool(_research)

    @router.get("/screen")
    async def screen(mode: str = "factor", keys: list[str] = Query(default=[]),
                     industry: str = "", concept: str = "",
                     limit: int = Query(10, ge=1, le=10)) -> dict:
        if (mode not in ("factor", "pullback") or (mode == "factor" and not keys)
                or len(keys) > 6 or len(industry) > 40 or len(concept) > 40):
            raise HTTPException(status_code=422, detail="invalid screen request")
        try:
            return await run_in_threadpool(_screen, mode, keys, industry, concept, limit)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return router
