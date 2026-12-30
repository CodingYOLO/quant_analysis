"""One separately approved read-only run per slot on 31 Dec, Asia/Shanghai.

Start early on the Mac. Do not access the website, SSH or credentials while waiting.
The only local outputs are exclusive attempt markers and count-only receipts.
"""
from datetime import date, datetime, timedelta
from hashlib import sha256
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Asia/Shanghai")
DAY = date(2026, 12, 31)
SLOTS = {"spot": ("09:40", 5, 1), "am": ("10:55", 3, 61), "pm": ("13:01", 3, 11)}
UNITS = {f"volume_x{x}_counter_x{y}" for x in (1, 100) for y in (1, 100)}
BUILDERS = ("batch2", "context", "pool", "quality", "research", "signals", "studies", "v2")
BUILD_SHA = "a203af1468fc778c1118a76d5c0acf0836e30ebb12d641e6afeb0dddaf006ab3"
# Reviewed Dec 31 payloads, with the single permitted unit argument normalized.
PROGRAM_SHA = {
    "spot": "b897762915a3948d2e38929a98d9b93bca687501dc9745114a68180fe7670d55",
    "am": "080bccff726e1a75aaf4eaaf655431eda45f3405018c11d26532c354704b598a",
    "pm": "3e914b650483bf7e84ffa7afc17a820d2ff4106234d00190478dfbdc2f77307f",
}
FAILURES = {"outside_approved_window", "missing_quote", "clock_or_delay", "source_or_clock",
            "unpaired_or_stale", "gap_or_phase_change", "no_raw",
            "source_tick_or_scale", "increment_or_interval", "window_not_proven",
            "outside_window_or_calendar", "missing_prerequisite"}


def require(condition):
    if not condition:
        raise ValueError


def window(slot):
    stamp, minutes, _ = SLOTS[slot]
    start = datetime.fromisoformat(f"{DAY}T{stamp}").replace(tzinfo=TZ)
    return start, start + timedelta(minutes=minutes)


def program(slot, match):
    require(slot in SLOTS and (match is None if slot == "spot" else match in UNITS))
    paths = [ROOT / "scripts" / f"prepare_mcp_{name}.py" for name in BUILDERS]
    require(all(p.resolve(strict=True) == p for p in paths))
    require(sha256(b"".join(p.read_bytes() for p in paths)).hexdigest() == BUILD_SHA)
    from scripts import prepare_mcp_quality as qa
    # Freeze a distinct approved copy in memory. No date flag, no mutation of
    # the Dec 30 files and no fallback to that day's receipts.
    base = qa.probe_source() if slot == "spot" else qa.continuity_source(slot, match)
    old = 'APPROVED_DAY = "2026-12-30"'
    require(base.count(old) == 1)
    source = base.replace(old, 'APPROVED_DAY = "2026-12-31"')
    if match is not None:
        require(source.count(match) == 1)
    normalized = source if match is None else source.replace(match, "volume_x1_counter_x1")
    require(sha256(normalized.encode()).hexdigest() == PROGRAM_SHA[slot])
    compile(source, "<approved-read>", "exec")
    return source.encode()


def target():
    manual = ROOT / "docs" / "Codex接管与运维手册.md"
    require(manual.resolve(strict=True) == manual)
    targets = set(re.findall(r"^ssh ([a-z_][a-z0-9_-]{0,30}@(?:[0-9]{1,3}\.){3}[0-9]{1,3}) ",
                             manual.read_text(), re.M))
    require(len(targets) == 1)
    dest = targets.pop()
    ipaddress.IPv4Address(dest.split("@")[1])
    return dest


def decode(data):
    def unique(items):
        require(len(items) == len(dict(items)))
        return dict(items)
    require(0 < len(data) <= 2048)
    obj = json.loads(data, object_pairs_hook=unique)
    require(type(obj) is dict)
    return obj


def counters(row, *, require_match=True):
    require(set(row) == {"paired", "matched", "units"})
    units = row["units"]
    require(type(units) is dict and set(units) == UNITS)
    require(all(type(v) is int and v in (0,1)
                for v in (row["paired"], row["matched"], *units.values())))
    require(row["paired"] == 1 and row["matched"] == sum(units.values()))
    require(not require_match or row["matched"] == 1)
    return next((k for k,v in units.items() if v), None)


def receipt(slot, row):
    """Never pass through arbitrary response keys, text, values or exception details."""
    if slot == "spot":
        if "skipped" in row:
            reason = row["skipped"]
            return {"skipped": reason if reason in FAILURES else "probe_failed"}
        require(row.get("assumption") == "amount_yuan" and row.get("enables_access") is False)
        require(all(type(row[k]) is int and row[k] == 1 for k in ("observed", "priced")))
        keep = {k:row[k] for k in ("paired", "matched", "units")}
        if counters(keep, require_match=False) is None:
            keep["skipped"] = "units_unresolved"
        return keep
    require(row["slot"] == slot and row["approved_for_analysis"] is False)
    out = {k:row[k] for k in ("frames", "checked_steps", "active_steps", "windows")}
    count = SLOTS[slot][2]
    require(all(type(row[k]) is int for k in ("frames", "checked_steps", "active_steps")))
    require(0 <= row["frames"] <= count and row["checked_steps"] == max(row["frames"]-1,0)
            and 0 <= row["active_steps"] <= row["checked_steps"])
    expected = [n for n in (5,15,30) if 2*n < row["frames"]]
    windows = row["windows"]
    require(type(windows) is list and all(type(v) is int for v in windows)
            and windows == expected[:len(windows)])
    if "stopped" in row:
        reason = row["stopped"]
        out["stopped"] = reason if reason in FAILURES else "sampling_failed"
    else:
        require(row["frames"] == count and row["active_steps"] and windows == expected)
        first, last = (datetime.fromisoformat(row[k]) for k in ("first_check","last_check"))
        start, end = window(slot)
        require(start <= first < end+timedelta(seconds=9)
                and abs((last-first).total_seconds() - 30*(count-1)) <= 20)
    return out


def read_record(folder, name):
    path = folder / (name+".json")
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        st = os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
                and st.st_mode & 0o077 == 0 and datetime.fromtimestamp(st.st_mtime,TZ).date() == DAY)
        result = decode(f.read(2049))
        require(os.fstat(f.fileno()) == path.lstat() and st.st_mtime_ns == path.stat().st_mtime_ns)
    if name == "spot":
        lo,hi = window("spot")
        require(lo <= datetime.fromtimestamp(st.st_mtime,TZ) < hi)
    return result


def prerequisite(folder, slot):
    # One receipt for this date, no competing spot markers or stray copies.
    names = {p.name for p in folder.iterdir()}
    allowed = {slot+".attempt"}
    if slot != "spot":
        allowed.add("spot.json")
    if slot == "pm":
        allowed.add("am.json")
    require(names <= allowed)
    if slot == "spot":
        return None
    if "am.json" in names:
        am = read_record(folder, "am")
        # A scale/timing contradiction during AM must not promote a PM read.
        require(am.get("skipped") == "outside_window" or
                am == dict(frames=61, checked_steps=60, active_steps=am.get("active_steps"),
                           windows=[5,15,30]) and type(am["active_steps"]) is int
                and 1 <= am["active_steps"] <= 60)
    return counters(read_record(folder, "spot"))


def request(slot, match, clock):
    lo,hi = window(slot)
    require(lo <= clock() < hi)
    source = program(slot,match)
    dest = target()
    args = ["/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=7",
            "-o", "ConnectionAttempts=1", "-o", "StrictHostKeyChecking=yes",
            "-o", "UpdateHostKeys=no", "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
            dest, "cd ~/astock-agent && OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 "
                  "nice -n 15 .venv/bin/python -B -"]
    require(lo <= clock() < hi)
    proc = subprocess.run(args,input=source,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          timeout=30+(SLOTS[slot][2]-1)*30,check=False)
    require(proc.returncode == 0)
    return receipt(slot,decode(proc.stdout))


def execute(root, slot, clock, sleep, invoke):
    now = clock()
    start, end = window(slot)
    if now.date()!=DAY or now < start-timedelta(hours=1):
        return {"skipped":"outside_approved_day_or_early"}
    base = root/"reports"
    folder = base/"v34_20261231"
    require(base.resolve(strict=True)==base)
    folder.mkdir(mode=0o700,exist_ok=True)
    require(folder.resolve(strict=True)==folder and folder.stat().st_uid==os.getuid()
            and folder.stat().st_mode & 0o077 == 0)
    marker, output = (folder/(slot+"."+ext) for ext in ("attempt","json"))
    if os.path.lexists(output):
        return {"skipped":"already_recorded"}
    try:
        fd = os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    except FileExistsError:
        return {"skipped":"already_attempted"}
    with os.fdopen(fd,"w") as f:
        if os.path.lexists(output):
            return {"skipped":"already_recorded"}
        try:
            while now < start:
                sleep(min(30,(start-now).total_seconds()))
                after = clock()
                require(after >= now)
                now = after
            if now>=end:
                result = {"skipped":"outside_window"}
            else:
                try:
                    match = prerequisite(folder,slot)
                except Exception:
                    result = {"skipped":"missing_or_conflicting_evidence"}
                else:
                    result = invoke(slot,match,clock)
        except Exception:
            result = {"skipped":"check_failed_no_retry"}
        json.dump(result,f,sort_keys=True,allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
        require(marker.lstat().st_ino == os.fstat(f.fileno()).st_ino)
        os.link(marker,output,follow_symlinks=False)
        marker.unlink()
    return result


if __name__ == "__main__":
    sys.path.insert(0,str(ROOT))
    os.umask(0o077)
    try:
        require(len(sys.argv)==2 and sys.argv[1] in SLOTS)
        answer = execute(ROOT,sys.argv[1],lambda:datetime.now(TZ),time.sleep,request)
    except Exception:
        answer = {"skipped":"cannot_confirm_local_state"}
    print(json.dumps(answer,sort_keys=True))
