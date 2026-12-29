"""Bounded, count-only L1 QA. No subscriptions, data files, retries or live grants.

Inject the reviewed single-symbol check as 'audit' in an isolated interpreter.
The operator must verify the one-shot result and authorization before emitting
a continuation. Never use this process to answer a financial query.
"""
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import math
import time

# One dated acceptance, not the application's market calendar.
SLOTS = {"am": ("10:55", 61, "continuous_am"),
         "pm": ("13:01", 11, "continuous_pm")}
MATCHES = {f"volume_x{v}_counter_x{c}": (v, c) for v in (1, 100) for c in (1, 100)}


def paired_frame(audit, raw, batch, end, expected_phase, match):
    from mcp_server import v34_window as window
    status = batch["status"]
    start = window.wire.session_start(end)
    quote = raw["data"][audit.SYMBOL]
    if not (raw["ok"] is True and batch["data_kind"] == status["data_kind"] == "REAL"
            and batch["trade_date"] == end.date().isoformat() and batch["live"] is True
            and batch["source"] == "Web L1; merged fallback excluded"
            and status["source"] == "全推" and status["trade_day_confirmed"] is True
            and status["market_state"] == status["clock_phase"] == expected_phase
            and status["freshness"] == "live" and status["feed_running"] is True
            and 0 <= (end-datetime.fromisoformat(status["fullpush_updated_at_utc"])).total_seconds() <= 15
            and len(batch["rows"]) == 1 and batch["rows"][0]["available"] is True
            and batch["rows"][0]["symbol"] == quote["ts_code"] == audit.SYMBOL
            and start <= quote["ts"] <= end.timestamp() and end.timestamp()-quote["ts"] <= 15
            and all(quote[f] == batch["rows"][0]["quote"][f]
                    for f in ("price", "ts", "pct_chg", "prev_close"))):
        return None
    data = window.vector(raw["data"], set(), end, [audit.SYMBOL])
    return data if window.unit_evidence(data)["units"][match] == 1 else None


def check_increment(old, new, match):
    """Cross-check the vector calculation with a scalar decimal reconciliation."""
    from mcp_server import v34_window as window
    import numpy as np
    ts, price, prev, amount, inside, outside, vol, low, high = range(9)
    if new[0,ts] <= old[0,ts] or new[0,prev] != old[0,prev]:
        return False
    valid, line = window.interval_flow(np.stack((old,new)), np.array([True]))
    if not valid[0]:
        return False
    def diff(k):
        return Decimal(str(new[0,k])) - Decimal(str(old[0,k]))
    vs, cs = MATCHES[match]
    shares = diff(vol)*vs
    if not shares:
        return not any(diff(i) for i in (price, amount, inside, outside, low, high))
    value = diff(amount)/shares * ((diff(outside)-diff(inside))*cs)
    return math.isclose(line[-1,0]*1e8, float(value), rel_tol=1e-7, abs_tol=.01)


def run(audit, slot, match, calendar, now, fetch, monotonic=time.monotonic, sleep=time.sleep):
    from mcp_server import v34_window as window
    import numpy as np
    report = dict(slot=slot, frames=0, checked_steps=0, active_steps=0, windows=[],
                  approved_for_analysis=False)
    def stop(reason):
        report["stopped"] = reason
        return report
    if slot not in SLOTS or match not in MATCHES:
        return stop("missing_prerequisite")
    at, count, phase = SLOTS[slot]
    scheduled = datetime.fromisoformat(audit.APPROVED_DAY+"T"+at).replace(tzinfo=audit.TZ)
    try:
        initial = now()
        if not (scheduled <= initial < scheduled+timedelta(minutes=3)
                and calendar(Path("data_cache"), initial)[0] is True):
            return stop("outside_window_or_calendar")
        started = monotonic()
        samples, times = [], []
        for i in range(count):
            due = started+30*i
            if i:
                sleep(max(0, due-monotonic()))
            before = now()
            if (abs(monotonic()-due)>2 or abs((before-initial).total_seconds()-30*i)>3
                    or window.wire.session_start(before) != window.wire.session_start(initial)):
                return stop("gap_or_phase_change")
            raw = fetch("/api/realtime/raw?codes="+audit.SYMBOL)
            if not raw.get("ok") or not raw.get("data",{}).get(audit.SYMBOL):
                return stop("no_raw")
            batch = fetch("/api/mcp/quotes?codes="+audit.SYMBOL)
            end = now()
            if not 0 <= (end-before).total_seconds() <= 8 or not 0 <= monotonic()-due <= 9:
                return stop("clock_or_delay")
            frame = paired_frame(audit, raw, batch, end, phase, match)
            if frame is None:
                return stop("source_tick_or_scale")
            if i:
                elapsed = (end-times[-1]).total_seconds()
                if not 20 <= elapsed <= 40 or not check_increment(samples[-1], frame, match):
                    return stop("increment_or_interval")
                report["checked_steps"] += 1
                report["active_steps"] += int(frame[0,6]>samples[-1][0,6])
            samples.append(frame)
            times.append(end)
            report["frames"] += 1
            if i in (10, 30, 60):
                span = (end-times[0]).total_seconds()
                tick_span = frame[0,0] - samples[0][0,0]
                valid, _ = window.interval_flow(np.stack(samples), np.array([True]))
                if (not valid[0] or report["active_steps"] == 0
                        or max(abs(span-30*i), abs(tick_span-30*i)) > 20):
                    return stop("window_not_proven")
                report["windows"].append(i//2)
        report["first_check"] = times[0].isoformat(timespec="seconds")
        report["last_check"] = times[-1].isoformat(timespec="seconds")
        return report
    except Exception as exc:
        # Never return a response, path, symbol, header, configuration or exception text.
        return stop(type(exc).__name__)
