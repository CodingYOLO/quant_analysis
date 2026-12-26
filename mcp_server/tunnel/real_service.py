"""Private Mac REAL service. Transport retries never read a website or replay a query."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
import json
import logging
import math
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import sys
import tempfile
import threading
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mcp_server.tunnel import archive_check as archive, breadth_control as owner
from mcp_server.tunnel import control as c, real_channel as channel, owner_session

HERE = Path(__file__).resolve()
STOP = c.STATE / "real.stop"
PAUSED = c.STATE / "resident.paused"
STATUS = c.STATE / "resident.status"
APPROVE = c.ROOT / "approve"
BACKOFF = (5, 15, 30, 60, 300)
log = logging.getLogger("astock.resident")
log.propagate = False
_IN_REQUEST = ContextVar("astock_in_request", default=False)
# Bound contention by the existing owner prompt wait, independent of call volume.
QUEUE_SECONDS = 32


def configure_log(name):
    # Separate writers. No subprocess output, input, identifiers, response or traceback.
    path = c.STATE / ("resident." + name + ".log")
    if path.exists() or path.is_symlink():
        c.private(path)
    handler = RotatingFileHandler(path, maxBytes=128 * 1024, backupCount=2, encoding="utf8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def save(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as f:
        json.dump(value, f)
    os.replace(f.name, path)


def state(event, pid=None):
    save(STATUS, dict(state=event, pid=pid, checked=int(time.time())))


def policy():
    return owner.check_only(owner.read_config(owner.LOCAL), c.settings()["tunnel_id"])


def stopped():
    return PAUSED.exists() or STOP.exists()


def site_window(path):
    """Mirror existing site resource groups. Never persist arguments or symbols."""
    route, _, query = path.partition("?")
    if route.startswith("/api/mcp/v2/") or route in ("/api/mcp/v3/pool","/api/mcp/v3/research","/api/mcp/v3/signals"):
        return "v2", 5
    if route == "/api/mcp/research":
        return "research", 2 if "scope=close_" in query else 1
    return {"/api/mcp/market": ("market",1), "/api/mcp/quotes": ("quotes",1),
            "/api/mcp/screen": ("screen",2), "/api/mcp/technical": ("technical",10)}.get(route)


def before_read(path, check):
    """Called under the shared request lock, once for each actual website GET."""
    check()
    rule = site_window(path)
    if not rule:
        return
    key, interval = rule
    state_path = c.STATE / "resident.routes"
    seen = {}
    if state_path.exists() or state_path.is_symlink():
        c.private(state_path)
        if state_path.stat().st_size > 1024:
            raise ValueError
        seen = json.loads(state_path.read_bytes())
        if (type(seen) is not dict or not seen.keys() <=
                {"v2","research","market","quotes","screen","technical"}
                or not all(type(x) in (int,float) and math.isfinite(x) and x>=0 for x in seen.values())):
            raise ValueError
    stamp = time.monotonic()
    seen = {k:v for k,v in seen.items() if 0 <= stamp-v < 11}
    if key in seen:
        # Deduct elapsed time since this group's most recent reservation.
        wait = interval + .1 - (stamp-seen[key])
        if wait > 0:
            time.sleep(wait)
            check()
    seen[key] = time.monotonic()
    save(state_path, seen)
    if key == "v2":
        # The server starts its shared 5 s window on arrival. The first SSH
        # round trip can take longer than the next. A response is an upper
        # bound on arrival. Keep the initial mark for interrupted attempts.
        def completed():
            seen[key] = time.monotonic()
            save(state_path, seen)
        return completed


@contextmanager
def request_slot(recipient):
    """Serialize both clients. A queued call may not prompt again or change sessions."""
    if _IN_REQUEST.get():
        raise PermissionError
    with (c.STATE / "resident.request.lock").open("a") as lock:
        ticket = None
        if c.locked(lock):
            if not recipient:
                raise PermissionError
            deadline = time.monotonic() + QUEUE_SECONDS
            prior = owner_session.exchange("current")
            if prior != "denied" and not re.fullmatch("[0-9a-f]{32}", prior):
                raise PermissionError
            while True:
                left = deadline - time.monotonic()
                if left <= 0 or stopped():
                    raise PermissionError
                time.sleep(min(.05, left))
                if not c.locked(lock):
                    break
            # A caller arriving during the first prompt can use its successful
            # grant. Denial, expiry and revocation never cause a second prompt.
            ticket = owner_session.exchange("current")
            if (time.monotonic() >= deadline or not re.fullmatch("[0-9a-f]{32}", ticket)
                    or prior not in ("denied", ticket)):
                raise PermissionError
        token = _IN_REQUEST.set(True)
        try:
            yield ticket
        finally:
            _IN_REQUEST.reset(token)


def prompt_spacing():
    """Standalone tools have no shared session. Debounce only their prompts."""
    path = c.STATE / "standalone.prompt"
    history = []
    if path.exists() or path.is_symlink():
        c.private(path)
        history = json.loads(path.read_bytes())
        if not isinstance(history,list) or len(history)!=1:
            raise ValueError
    if not archive.admit(history, time.time()):
        raise PermissionError
    save(path, history)


class ArchiveRequest:
    """Fresh receipt in RAM only. The request cannot choose SSH host, command or arguments."""
    def __init__(self, cfg, *, recipient=None):
        self.cfg = cfg
        self.receipt = None
        self.recipient = recipient
        self._ticket = None

    def valid(self):
        return not stopped() and policy() == self.cfg

    def confirm(self, options):
        return owner.confirm(APPROVE, **options)

    def recheck(self):
        if self.recipient and (not self._ticket or
                owner_session.exchange("check " + self._ticket) != "ok"):
            raise PermissionError

    @contextmanager
    def approval(self, options, queued_ticket=None):
        if self.recipient is None:
            # Legacy standalone readers. Both resident entry points require a session.
            if self.confirm(options) is not True:
                raise PermissionError
            yield
            return
        ticket = queued_ticket or owner_session.exchange(self.recipient)
        if not re.fullmatch("[0-9a-f]{32}", ticket):
            raise PermissionError
        self._ticket = ticket
        try:
            self.recheck()
            yield
            self.recheck()
        finally:
            self._ticket = None

    @contextmanager
    def authorized(self, tool, purpose=None, allowed=lambda: True):
        from mcp.server.mcpserver.exceptions import ToolError
        reason = "access_denied"
        try:
            if not self.valid() or not allowed():
                raise PermissionError
            now = datetime.now(archive.SHANGHAI)
            if purpose is None and (now.weekday() > 4 or (now.hour, now.minute) < (15, 2)):
                reason = "outside_close"
                raise ValueError
            # Both recipients serialize on the same Mac. Never count successful reads.
            reason = "busy"
            with request_slot(self.recipient) as queued_ticket:
                reason = "access_denied"
                if (not self.valid() or not allowed()
                        or datetime.now(archive.SHANGHAI).date() != now.date()):
                    raise PermissionError
                if not self.recipient:
                    reason = "prompt_spacing"
                    prompt_spacing()
                reason = "owner_denied"
                options = {"archive_check": True} if purpose is None else {"purpose": purpose}
                with self.approval(options, queued_ticket):
                    reason = "access_denied"
                    after = datetime.now(archive.SHANGHAI)
                    if after.date() != now.date() or not self.valid() or not allowed():
                        raise PermissionError
                    reason = "archive_unavailable" if purpose is None else "data_unavailable"
                    def still_authorized():
                        if (not self.valid() or not allowed()
                                or datetime.now(archive.SHANGHAI).date()!=now.date()):
                            raise PermissionError
                        self.recheck()

                    from mcp_server.real_access import scheduled_reads
                    with scheduled_reads(lambda path: before_read(path, still_authorized)):
                        yield after
                    reason = "access_denied"
                    if (not self.valid() or not allowed()
                            or datetime.now(archive.SHANGHAI).date() != now.date()):
                        raise PermissionError
                log.info("%s verified", tool)
        except Exception:
            log.info("%s %s", tool, reason)
            message = {"outside_close": "当前不在当日收盘核验时段",
                       "busy": "本机串行队列繁忙或等待时会话已失效",
                       "prompt_spacing": "旧版手动身份提示限流",
                       "owner_denied": "Mac 本人未确认、已锁屏或授权服务不可用",
                       "access_denied": "只读会话已失效或访问条件未满足",
                       "data_unavailable": "数据源、交易时段、时效或覆盖未通过验证",
                       "archive_unavailable": "当日归档暂时无法核验"}.get(reason, "访问条件未满足")
            raise ToolError(message + "，无可用数字，勿自动重试。") from None

    def __call__(self):
        with self.authorized("get_market_overview") as after:
            try:
                archive.report(self.receipt, after)
            except ValueError:
                self.receipt = None
                self.receipt = archive.collect()
            return archive.report(self.receipt, datetime.now(archive.SHANGHAI))


def build_service(*, resident=False):
    from mcp_server.tunnel import financial_tools
    guard = ArchiveRequest(policy(), recipient="real" if resident else None)
    if not financial_tools.permissions():
        return archive.server_for(guard)
    return financial_tools.build(guard)


def child():
    if "CONTROL_PLANE_API_KEY" in os.environ or stopped():
        raise c.Failure("隔离或运行状态不符。")
    c.private(c.STATE, True)
    c.private(APPROVE)
    configure_log("access")
    build_service(resident=True).run(transport="stdio")


def profile(directory, cfg):
    if not all(re.fullmatch(r"[/A-Za-z0-9_.-]+", str(p)) for p in (c.PYTHON, HERE)):
        raise c.Failure("运行路径不符合要求。")
    command = f"/usr/bin/env -i PATH=/usr/bin:/bin {c.PYTHON} -I -B {HERE} child"
    return c.stdio_profile(directory, cfg, command, channel.NAME)


def read_events(stream, events):
    for line in stream:
        kind = c.inspect_line(line)
        if kind:
            events.add(kind)


def monitor(proc, directory, events):
    """supervise without a session deadline. Never log raw client output."""
    next_check = 0
    last_good = time.monotonic()
    previous = None
    while not stopped():
        if events & {"billing", "auth_or_quota"}:
            return "billing" if "billing" in events else "auth_or_quota"
        if proc.poll() is not None or "network" in events:
            return "network"
        now = time.monotonic()
        if now >= next_check:
            try:
                ok = channel.polled(directory, proc.pid)
            except (OSError, subprocess.TimeoutExpired):
                ok = False
            if ok:
                last_good = now
            elif now - last_good >= 50:
                return "network"
            label = "online" if ok else "connecting"
            if previous != label:
                log.info(label)
                previous = label
            state(label, proc.pid)
            next_check = now + (15 if ok else 3)
        time.sleep(.5)
    return "stopped"


def connect(directory, cfg, key):
    path = profile(directory, cfg)
    env = dict(c.CLEAN, HOME=str(directory), NO_PROXY="127.0.0.1,localhost", CONTROL_PLANE_API_KEY=key)
    if cfg["https_proxy"]:
        env["HTTPS_PROXY"] = cfg["https_proxy"]
    try:
        channel.verify_scope(directory, cfg, env)
    except (channel.TemporaryNetworkError, subprocess.TimeoutExpired):
        return "network"
    except c.Failure:
        return "scope_or_auth"
    if stopped() or policy() != cfg:
        return "stopped"
    args = [c.CLIENT, "run", "--profile-file", path, "--health.url-file", directory / "health.url",
            "--mcp.stdio-send-initialized-notification", "--control-plane.initial-poll-timeout", "3s",
            "--control-plane.max-inflight", "2", "--mcp.max-concurrent-requests", "2",
            "--log.format", "json", "--log.level", "info"]
    # Keep launchd's job group. Its cleanup also covers an unexpected supervisor crash.
    proc = subprocess.Popen(args, env=env, cwd=directory, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    del env["CONTROL_PLANE_API_KEY"]
    events = set()
    reader = threading.Thread(target=read_events, args=(proc.stdout, events), daemon=True)
    reader.start()
    try:
        result = monitor(proc, directory, events)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        reader.join(timeout=1)
        proc.stdout.close()
    # The last line may be a hard failure emitted immediately before exit.
    if "billing" in events:
        return "billing"
    if "auth_or_quota" in events:
        return "auth_or_quota"
    return result


def supervise(cfg):
    state("keychain")
    try:
        key = c.credential(STOP)
    except c.Failure:
        return "stopped" if stopped() else "keychain_locked"
    failures = 0
    while not stopped():
        if policy() != cfg:
            return "changed"
        state("connecting")
        started = time.monotonic()
        with tempfile.TemporaryDirectory(dir=c.STATE, prefix="resident-") as tmp:
            result = connect(Path(tmp), cfg, key)
        if result != "network":
            return result
        if time.monotonic() - started > 120:
            failures = 0
        delay = BACKOFF[min(failures, len(BACKOFF)-1)]
        log.info("retry in %ds", delay)
        state("retry")
        failures += 1
        until = time.monotonic() + delay
        while time.monotonic() < until and not stopped():
            time.sleep(.5)
    return "stopped"


def run():
    c.private(c.STATE, True)
    configure_log("service")
    if PAUSED.exists():
        return
    with (c.STATE / "real.lock").open("a") as lock:
        if c.locked(lock):
            state("busy")
            return
        reason = "configuration"
        try:
            c.private(APPROVE)
            c.preflight()
            cfg = policy()
            archive.check_script()
            with c.single_client():
                if PAUSED.exists():
                    return
                STOP.unlink(missing_ok=True)
                log.info("starting")
                with owner_session.resident(APPROVE):
                    reason = supervise(cfg)
        except KeyboardInterrupt:
            reason = "stopped"
        except (c.Failure, OSError, ValueError, subprocess.SubprocessError):
            log.warning("preflight_or_local_failure")
        if reason != "stopped":
            PAUSED.touch(mode=0o600)
        state(reason)
        log.info(reason)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, c.interrupt)
    if sys.argv[1:] == ["child"]:
        child()
    elif sys.argv[1:] == ["run"]:
        run()
    else:
        raise SystemExit(2)
