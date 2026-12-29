"""Single supervised diagnostic over existing loopback GETs. No CLI host or symbol input.

For a scheduled check, stream the reviewed candidate and this script to a separate
python -B process in the website directory. No files or raw quotes are returned.
"""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import base64
import http.client
import json

TZ = ZoneInfo("Asia/Shanghai")
APPROVED_DAY = "2026-12-30"
SYMBOL = "600519.SH"


def one_get(path):
    from app.config import Settings
    # get_settings() ensures directories exist. A probe must never do that.
    settings = Settings()
    if settings.fullpush_demo or not settings.fullpush_token:
        raise ValueError
    username,password = settings.web_username,settings.web_password
    if not username or not password:
        raise ValueError
    auth = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    conn = http.client.HTTPConnection("127.0.0.1",8000,timeout=3)
    try:
        conn.request("GET",path,headers={"Authorization":"Basic "+auth,"Accept":"application/json"})
        response = conn.getresponse()
        if response.status!=200:
            raise RuntimeError("GET "+str(response.status))
        raw = response.read(65537)
        if len(raw)>65536:
            raise ValueError
        return json.loads(raw)
    finally:
        conn.close()


def inspect_pair(raw, batch, now):
    from mcp_server import v34_window as window
    phase = window.wire.session_start(now)
    s = batch["status"]
    if not (batch["data_kind"]==s["data_kind"]=="REAL" and s["trade_day_confirmed"] is True
            and batch["source"]=="Web L1; merged fallback excluded" and batch["live"] is True
            and batch["trade_date"]==now.date().isoformat() and s["source"]=="全推"
            and s["clock_phase"]==s["market_state"]=="continuous_am"
            and s["feed_running"] is True and s["freshness"]=="live"
            and 0<=(now-datetime.fromisoformat(s["fullpush_updated_at_utc"])).total_seconds()<=15
            and len(batch["rows"])==1 and batch["rows"][0]["available"] is True
            and batch["rows"][0]["symbol"]==SYMBOL and raw["ok"] is True):
        return {"skipped":"source_or_clock"}
    quote = raw["data"][SYMBOL]
    paired = batch["rows"][0]["quote"]
    if not (quote and quote["ts_code"]==SYMBOL and phase<=quote["ts"]<=now.timestamp()
            and now.timestamp()-quote["ts"]<=15 and all(quote[k]==paired[k] for k in ("ts","price","prev_close","pct_chg"))):
        return {"skipped":"unpaired_or_stale"}
    data = window.vector(raw["data"],set(),now,[SYMBOL])
    return dict(window.unit_evidence(data),paired=1)


def check(clock,fetch,calendar):
    start = clock()
    if not (start.date().isoformat()==APPROVED_DAY and start.weekday()<5 and "0940"<=start.strftime("%H%M")<"0945"
            and calendar(Path("data_cache"),start)[0] is True):
        return {"skipped":"outside_approved_window"}
    raw = fetch("/api/realtime/raw?codes="+SYMBOL)
    if not raw.get("ok") or not raw.get("data",{}).get(SYMBOL):
        return {"skipped":"missing_quote"}
    batch = fetch("/api/mcp/quotes?codes="+SYMBOL)
    end = clock()
    if not 0<=(end-start).total_seconds()<=8 or end.strftime("%H%M")>="0945":
        return {"skipped":"clock_or_delay"}
    return inspect_pair(raw,batch,end)


if __name__=="__main__":
    from mcp_server.factor_screen_preview import cached_session
    try:
        summary = check(lambda: datetime.now(TZ),one_get,cached_session)
    except Exception as exc:
        # No exception text, URLs, credentials, samples or automatic replay.
        summary = {"skipped":type(exc).__name__}
    print(json.dumps(summary,sort_keys=True))
