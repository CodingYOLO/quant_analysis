"""Narrow, read-only adapter to the existing Web process over a local SSH tunnel."""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import urllib.parse
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone, timedelta
from pathlib import Path

from dotenv import dotenv_values

from mcp_server.freshness import session_evidence, tick_evidence


_CODE = re.compile(r"\d{6}\.(?:SH|SZ|BJ)\Z")
_FIELDS = ("name", "price", "pct_chg", "open", "high", "low", "prev_close", "vol", "amount", "ts")
_ROOT = Path(__file__).resolve().parents[1]
_BEFORE_GET = ContextVar("astock_before_get", default=None)


@contextmanager
def scheduled_reads(before_get):
    """A scheduler can return a completion hook for this one HTTP attempt."""
    token = _BEFORE_GET.set(before_get)
    try:
        yield
    finally:
        _BEFORE_GET.reset(token)


class RealSnapshotAccess:
    """One GET endpoint, one canonical symbol, no provider construction or Web imports."""

    def __init__(self, *, port: int | None = None, env_file: Path | None = None) -> None:
        raw_port = port if port is not None else int(os.environ.get("ASTOCK_MCP_TUNNEL_PORT", "18764"))
        if not 1 <= raw_port <= 65535:
            raise ValueError("Invalid local tunnel port")
        self._port = raw_port
        self._env_file = env_file or _ROOT / ".env"

    def stock_quote(self, code: str) -> dict:
        symbol = code.strip().upper()
        if not _CODE.fullmatch(symbol):
            raise ValueError("Use one canonical A-share code, such as 600000.SH")
        path = f"/api/realtime/raw?{urllib.parse.urlencode({'codes': symbol})}"
        body = self._read_web(path)
        try:
            raw = body["data"][symbol]
        except (KeyError, TypeError):
            raise RuntimeError("Unexpected Web API response") from None
        now = datetime.now(timezone.utc)
        observed = now.isoformat(timespec="seconds")
        if raw is None:
            return {"data_kind": "REAL", "source": "existing Web in-memory realtime snapshot",
                    "symbol": symbol, "observed_at_utc": observed, "available": False,
                    "notice": "No quote in the current Web process snapshot; no fallback or paid-data request was made."}
        if not isinstance(raw, dict):
            raise RuntimeError("Unexpected Web API quote type")
        quote = {key: raw[key] for key in _FIELDS if key in raw}
        quote_time = None
        age_seconds = None
        raw_ts = quote.get("ts")
        if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool) and 1577836800 <= raw_ts <= 2051222400:
            quote_time = datetime.fromtimestamp(raw_ts, timezone.utc)
            age_seconds = (now - quote_time) // timedelta(seconds=1)
        evidence = tick_evidence(now, quote)
        recent = evidence["usable"]
        return {"data_kind": "REAL", "source": "existing Web in-memory realtime snapshot",
                "symbol": symbol, "observed_at_utc": observed, "available": True,
                "quote": quote, "time_evidence": evidence,
                "session": session_evidence(now, None), "live": False,
                "quote_time_utc": quote_time.isoformat(timespec="seconds") if quote_time else None,
                "snapshot_age_seconds": age_seconds, "recent_within_5m": recent,
                "units": {"price": "CNY/share", "pct_chg": "%", "vol": "upstream raw units", "amount": "upstream raw units"},
                "notice": ("Quote timestamp is within five minutes; this alone does not prove the market is open."
                           if recent else "Quote is incomplete, stale or has an invalid time. Do not describe it as live.")}

    def _read_web(self, path: str, *, selection=None) -> dict:
        """Read one internally constructed GET path through the existing loopback tunnel."""
        headers = {"Accept": "application/json"}
        if selection is not None:
            from mcp_server import v3_pool_contract as pool
            from mcp_server import v3_research_contract as research
            from mcp_server import v3_signal_contract as signals
            contract = {pool.PATH: pool, research.PATH: research, signals.PATH: signals}.get(path)
            if contract is None:
                raise ValueError("Invalid selection route")
            headers[contract.HEADER] = contract.encode(selection)
        before_get = _BEFORE_GET.get()
        completed = before_get(path) if before_get is not None else None
        secrets = dotenv_values(self._env_file)
        username, password = secrets.get("WEB_USERNAME"), secrets.get("WEB_PASSWORD")
        if not username or not password:
            raise RuntimeError("Local Web credentials are unavailable")
        auth = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=5)
        try:
            connection.request("GET", path, headers={**headers,"Authorization": f"Basic {auth}"})
            response = connection.getresponse()
            if response.status == 429:
                raise RuntimeError("Web API HTTP 429: bounded read busy, pause before retry")
            if response.status == 503:
                raise RuntimeError("Web API HTTP 503: data or service unavailable, verify cache and authentication")
            if response.status != 200:
                raise RuntimeError(f"Web API returned HTTP {response.status}; check tunnel and local credentials")
            payload = response.read(65537)
        except TimeoutError:
            raise RuntimeError("Web read timed out; no automatic replay") from None
        except OSError:
            raise RuntimeError("Local SSH tunnel to Web API is unavailable") from None
        finally:
            try:
                connection.close()
            finally:
                if completed is not None:
                    completed()
        if len(payload) > 65536:
            raise RuntimeError("Web API response exceeded the 64 KiB limit")
        try:
            body = json.loads(payload)
        except ValueError:
            raise RuntimeError("Unexpected Web API response") from None
        if not isinstance(body, dict):
            raise RuntimeError("Unexpected Web API response")
        return body


class P0RealAccess(RealSnapshotAccess):
    """Fixed-path V1 adapter. Tool registration is separately scoped."""

    def status(self) -> dict:
        return self._read_web("/api/mcp/status")

    def market(self) -> dict:
        return self._read_web("/api/mcp/market")

    def last_close(self) -> dict:
        return self._read_web("/api/mcp/market?view=last_close")

    def technical(self, code, scopes):
        from mcp_server.batch_output import symbols_for
        from mcp_server.batch_policy import DAILY
        if not scopes or not scopes <= DAILY or symbols_for([code], set()) != [code]:
            raise ValueError("invalid daily selection")
        return self._read_web("/api/mcp/technical?" +
                              urllib.parse.urlencode({"code":code,"scope":sorted(scopes)}, doseq=True))

    def research(self, scopes=None) -> dict:
        """Keep live and closed requests disjoint."""
        if scopes is None:
            return self._read_web("/api/mcp/research")
        from mcp_server.batch_policy import CLOSE_SECTORS
        live = scopes <= {"research", "concept", "flow", "weakest"} and scopes & {"research", "concept"}
        closed = (scopes <= CLOSE_SECTORS | {"weakest"} and scopes & {"close_industry", "close_concept"}
                  and ("close_flow" not in scopes or "close_industry" in scopes))
        if not live and not closed:
            raise ValueError("invalid sector selection")
        return self._read_web("/api/mcp/research?" +
                              urllib.parse.urlencode({"scope": sorted(scopes)}, doseq=True))

    def screen(self, *, mode: str, keys: list[str] | None = None,
               industry: str = "", concept: str = "", limit: int = 10,
               view: str = "detail", changes: bool = False) -> dict:
        """Candidate only: bounded read-only factor cache query, not a REAL tool."""
        if mode not in ("factor", "pullback") or not 1 <= limit <= 10:
            raise ValueError("invalid screen mode or limit")
        selected = keys or []
        if len(selected) > 6 or len(industry) > 40 or len(concept) > 40:
            raise ValueError("invalid screen request")
        query = urllib.parse.urlencode({"mode": mode, "keys": selected, "industry": industry,
                                        "concept": concept, "limit": limit}, doseq=True)
        if view not in ("count", "candidates", "detail") or (changes and view == "count"):
            raise ValueError("invalid disclosure scope")
        if view != "detail":
            query += "&view=" + view
        if changes:
            query += "&changes=true"
        return self._read_web(f"/api/mcp/screen?{query}")

    def history(self, kind: str, minutes: int, names: list[str] | None = None,
                limit: int = 64) -> dict:
        if kind not in ("industry", "breadth") or not 1 <= minutes <= 60 or not 1 <= limit <= 64:
            raise ValueError("invalid history request")
        selected = names or []
        if len(selected) > 5 or any(not name or len(name) > 40 for name in selected):
            raise ValueError("invalid history names")
        query = urllib.parse.urlencode({"kind": kind, "minutes": minutes, "names": selected,
                                        "limit": limit}, doseq=True)
        return self._read_web(f"/api/mcp/history?{query}")

    def quotes(self, codes: list[str]) -> dict:
        symbols = [code.strip().upper() for code in codes]
        if not 1 <= len(symbols) <= 8 or len(set(symbols)) != len(symbols) or any(
                not _CODE.fullmatch(code) for code in symbols):
            raise ValueError("use 1..8 distinct canonical codes")
        query = urllib.parse.urlencode({"codes": symbols}, doseq=True)
        return self._read_web(f"/api/mcp/quotes?{query}")


class RawBatchPreview:
    """Unregistered, injected transport only. Never loop or start an SSH connection."""

    def __init__(self, read_get):
        import threading
        self._get = read_get
        self._lock = threading.Lock()
        self._last = float("-inf")

    def read(self, codes: list[str]) -> dict:
        import time
        from mcp_server.p0_preview import batch_quotes

        symbols = [code.strip().upper() for code in codes]
        if (not 1 <= len(symbols) <= 3 or len(set(symbols)) != len(symbols)
                or any(not re.fullmatch(r"(?:(?:600|601|603|605|688|689)[0-9]{3}\.SH|"
                                        r"(?:000|001|002|003|300|301)[0-9]{3}\.SZ)", c)
                       for c in symbols)):
            raise ValueError("preview requires one to three distinct SH/SZ stocks")
        with self._lock:
            if time.monotonic() - self._last < 2:
                raise RuntimeError("preview rate limit")
            self._last = time.monotonic()
        payload = self._get("/api/realtime/raw?" + urllib.parse.urlencode({"codes": ",".join(symbols)}))
        if not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(payload.get("data"), dict):
            raise RuntimeError("Missing raw snapshot")
        batch = batch_quotes(symbols, payload["data"].get)
        now = datetime.now(timezone.utc)
        for row in batch["rows"]:
            q = row["quote"] or {}
            row["evidence"] = tick_evidence(now, q)
            if row["evidence"]["usable"]:
                row["quote"] = {key: q[key] for key in ("price", "prev_close", "ts")}
            else:
                row.update(quote=None, available=False)
        return {**batch, "max_batch": 3, "data_kind": "MOCK" if payload.get("data_kind") == "MOCK" else "UNKNOWN",
                "live": False, "source": "Web raw; mixed or fallback source cannot be excluded",
                "observed_at_utc": now.isoformat(), "trade_day": None}
