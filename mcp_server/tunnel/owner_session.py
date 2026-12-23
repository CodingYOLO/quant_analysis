"""One Mac login, one in-memory owner grant. No network listener or data access."""
from contextlib import contextmanager
import logging
import os
import re
import secrets
import select
import socket
import socketserver
import stat
import subprocess
import tempfile
import threading
import time

from mcp_server.tunnel import control as c

DURATIONS = (30, 60, 240, 480)
DEFAULT = 480
log = logging.getLogger("astock.resident")


def duration():
    path = c.STATE / "session.minutes"
    if not path.exists() and not path.is_symlink():
        return DEFAULT
    c.private(path)
    value = path.read_text(encoding="ascii").strip()
    if value not in {str(m) for m in DURATIONS}:
        raise ValueError("授权时长无效")
    return int(value)


def set_duration(minutes):
    if type(minutes) is not int or minutes not in DURATIONS:
        raise ValueError("授权时长无效")
    c.private(c.STATE, True)
    with tempfile.NamedTemporaryFile(dir=c.STATE, mode="w", delete=False) as f:
        f.write(str(minutes))
    os.replace(f.name, c.STATE / "session.minutes")


class Console:
    """Serialize probes under the grant lock. Never reuse an epoch after helper failure."""
    def __init__(self, binary):
        self.binary = binary
        self.process = None
        self.instance = 0

    def close(self):
        proc, self.process = self.process, None
        if proc:
            proc.stdin.close()
            proc.stdout.close()
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

    def probe(self):
        if self.process is None or self.process.poll() is not None:
            self.close()
            c.private(self.binary)
            self.instance += 1
            self.process = subprocess.Popen(
                [self.binary, "--watch-session"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0, env=dict(c.CLEAN, HOME=str(c.HOME)))
        p = self.process
        try:
            p.stdin.write(b"probe\n")
            if select.select([p.stdout], [], [], 2)[0]:
                result = os.read(p.stdout.fileno(), 32)
                if result == b"locked\n":
                    return None
                if re.fullmatch(rb"[0-9]{1,20}\n", result):
                    return self.instance, int(result)
        except OSError:
            pass
        self.close()
        raise OSError("桌面状态不可用")


def grants():
    from mcp_server.tunnel import financial_tools as tools
    return tools.codex_permissions(), tools.permissions()


class Session:
    """Check a non-sliding grant on entry, between reads and before releasing results."""
    def __init__(self, probe, confirm, scopes=grants):
        self.probe, self.confirm, self.scopes = probe, confirm, scopes
        self.lock = threading.Lock()
        self.revision = 0
        self.pending = False
        self.ticket = None
        self.closed = False

    def clear(self):
        self.ticket = None
        self.revision += 1

    def snapshot(self):
        try:
            if self.closed:
                raise PermissionError
            epoch = self.probe()
            if epoch is None:
                self.clear()
                return None
            return epoch, duration(), self.scopes()
        except Exception:
            self.clear()
            raise

    def remaining(self, snapshot):
        if not self.ticket:
            return 0
        elapsed = time.monotonic() - self.start
        wall = time.time() - self.wall
        left = self.bound[1] * 60 - max(wall, elapsed)
        if self.bound != snapshot or min(wall, elapsed) < 0 or left <= 0:
            self.clear()
            return 0
        return left

    def handle(self, command):
        with self.lock:
            if command == "revoke":
                self.clear()
                log.info("session revoked")
                return "ok"
            if command.startswith("duration ") and command[9:] in {str(m) for m in DURATIONS}:
                self.clear()
                set_duration(int(command[9:]))
                log.info("session duration_changed")
                return "ok"
            if command not in {"status", "current", "codex", "real"} and not re.fullmatch("check [0-9a-f]{32}", command):
                return "denied"
            snapshot = self.snapshot()
            left = self.remaining(snapshot)
            if snapshot is None:
                return "locked"
            if command == "status":
                return f"status {snapshot[1]} {int(left)}"
            if command == "current":
                return self.ticket if left else "denied"
            if command.startswith("check "):
                return "ok" if left and command[6:] == self.ticket else "denied"
            if left:
                log.info("session reused %s", command)
                return self.ticket
            if self.pending:
                return "denied"
            self.pending = True
            revision = self.revision
        # A local revoke must take effect even while the OS prompt is on screen.
        try:
            log.info("session prompt %s", command)
            ok = self.confirm(command, snapshot[1])
            with self.lock:
                if ok is not True or revision != self.revision or snapshot != self.snapshot():
                    log.info("session denied")
                    return "denied"
                self.bound = snapshot
                self.start, self.wall = time.monotonic(), time.time()
                self.ticket = secrets.token_hex(16)
                log.info("session opened %s", command)
                return self.ticket
        finally:
            with self.lock:
                self.pending = False


def endpoint():
    c.private(c.STATE, True)
    return c.STATE / "owner.sock"


def check_socket(path):
    meta = path.lstat()
    if not stat.S_ISSOCK(meta.st_mode) or meta.st_uid != os.getuid() or meta.st_mode & 0o077:
        raise PermissionError


def exchange(command):
    path = endpoint()
    check_socket(path)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(32 if command in ("real", "codex") else 5)
        conn.connect(str(path))
        conn.sendall(command.encode("ascii") + b"\n")
        with conn.makefile("rb") as stream:
            reply = stream.readline(65)
        if not reply.endswith(b"\n") or len(reply) > 64:
            raise PermissionError
        return reply[:-1].decode("ascii")


class _Request(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        line = self.rfile.readline(65)
        if len(line) <= 64 and line.endswith(b"\n"):
            result = self.server.session.handle(line[:-1].decode("ascii"))
            self.wfile.write(result.encode("ascii") + b"\n")


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        log.warning("session unavailable")


@contextmanager
def serve(session):
    # The supervisor already owns real.lock. Its death makes all receipts unusable.
    path = endpoint()
    if path.exists() or path.is_symlink():
        check_socket(path)
        path.unlink()
    with _Server(str(path), _Request) as server:
        path.chmod(0o600)
        server.session = session
        thread = threading.Thread(target=server.serve_forever, args=(.1,), daemon=True)
        thread.start()
        try:
            yield
        finally:
            with session.lock:
                session.closed = True
                session.clear()
            server.shutdown()
            thread.join()
            path.unlink(missing_ok=True)


@contextmanager
def resident(binary):
    console = Console(binary)

    def confirm(channel, minutes):
        prefix = "--codex-" if channel == "codex" else "--"
        c.private(binary)
        return subprocess.run(
            [binary, prefix + "session-" + str(minutes)], timeout=26, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=dict(c.CLEAN, HOME=str(c.HOME))).returncode == 0

    try:
        console.probe()
        with serve(Session(console.probe, confirm)):
            yield
    finally:
        console.close()
