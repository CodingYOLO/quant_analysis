"""Mock-only CLI. Shared helpers for the isolated foreground STDIO supervisors."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import http.client
import json
import os
from pathlib import Path
import pwd
import re
import resource
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
HOME = Path.home()
STATE = HOME / ".config" / "astock-mcp-tunnel"
CLIENT = HOME / ".local" / "bin" / "tunnel-client"
PYTHON = ROOT / ".venv-mcp" / "bin" / "python"
TARGET = ROOT / "mcp_server" / "tunnel" / "observed_mock.py"
SECONDS = 600
CLEAN = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"}


class Failure(Exception):
    """Only messages safe to show in Terminal."""


def private(path, directory=False):
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Failure("配置或运行目录权限不安全，请检查归属和 0700/0600 权限。")


def settings():
    private(STATE, True)
    path = STATE / "mock.json"
    private(path)
    value = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(value, dict) or set(value) != {"tunnel_id", "https_proxy"}
            or not isinstance(value["tunnel_id"], str)
            or not re.fullmatch(r"tunnel_[0-9a-f]{32}", value["tunnel_id"])
            or value["https_proxy"] not in ("", "http://127.0.0.1:7897")):
        raise Failure("仅支持现有 Tunnel ID 和本机代理。检查本地 mock.json。")
    return value


def preflight():
    cfg = settings()
    if not all(os.access(p, os.X_OK) for p in (CLIENT, PYTHON)) or not TARGET.is_file():
        raise Failure("缺少 tunnel-client、.venv-mcp 或模拟服务入口。")
    version = subprocess.run([CLIENT, "--version"], env=CLEAN, capture_output=True,
                             timeout=5, check=True).stdout.split(b"+")[0].strip()
    if version != b"0.0.23":
        raise Failure("客户端版本与验证版本不符，请先重新核验。")
    return cfg


def profile(directory, cfg):
    # No shell interpolation, arbitrary server URL, command or real-data fallback.
    if not all(re.fullmatch(r"[/A-Za-z0-9_.-]+", str(p)) for p in (PYTHON, TARGET)):
        raise Failure("请使用无空格、仅含英文数字及常规路径符号的项目路径。")
    command = f"/usr/bin/env -i PATH=/usr/bin:/bin {PYTHON} -I -B {TARGET}"
    return stdio_profile(directory, cfg, command, "mock")


def stdio_profile(directory, cfg, command, name):
    if name not in ("mock", "astock-real"):
        raise Failure("未知隧道配置。")
    path = directory / (name + ".yaml")
    subprocess.run([CLIENT, "init", "--sample", "sample_mcp_stdio_local",
                    "--profile", name, "--profile-dir", directory,
                    "--tunnel-id", cfg["tunnel_id"], "--health-listen-addr", "127.0.0.1:0",
                    "--mcp-command", command], cwd=directory, env=dict(CLEAN, HOME=str(directory)),
                   capture_output=True, check=True, timeout=10)
    text = path.read_text()
    if not all(item in text for item in ('base_url: "https://api.openai.com"',
                                         '"env:CONTROL_PLANE_API_KEY"', '"127.0.0.1:0"',
                                         json.dumps(command), json.dumps(cfg["tunnel_id"]))):
        raise Failure("模板与验证配置不符。")
    return path


def terminate(proc):
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=3)
    except ProcessLookupError:
        proc.wait(timeout=3)


def credential(stop):
    print("请在 Mac 钥匙串中仅允许本次访问 astock-mcp-tunnel。", flush=True)
    proc = subprocess.Popen(["/usr/bin/security", "find-generic-password", "-a",
                             pwd.getpwuid(os.getuid()).pw_name, "-s", "astock-mcp-tunnel", "-w"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            env=dict(CLEAN, HOME=str(HOME)), start_new_session=True)
    until = time.monotonic() + 120
    try:
        while proc.poll() is None:
            if stop.exists() or time.monotonic() >= until:
                raise Failure("已停止等待钥匙串。")
            time.sleep(.1)
        key = proc.stdout.read(1025).removesuffix(b"\n")
        if proc.returncode or not re.fullmatch(rb"sk-[A-Za-z0-9_-]{18,1000}", key) or len(key) == 128:
            raise Failure("密钥不可用或疑似截断，请在钥匙串访问中核对完整内容。")
        return key.decode("ascii")
    finally:
        terminate(proc)
        proc.stdout.close()


def inspect_line(line):
    if re.search(rb"billing|payment|spend.limit|insufficient.quota|upgrade your plan|(?:status|http|response)[^0-9]{0,24}402\b", line, re.I):
        return "billing"
    if re.search(rb"unauthorized|forbidden|invalid.api.key|authentication failed|x509:|tls handshake|"
                 rb"(?:status|http|response)[^0-9]{0,24}(401|403|404|409|429)\b", line, re.I):
        return "auth_or_quota"
    if re.search(rb"connection refused|no such host|connection reset|i/o timeout|network is unreachable|context deadline exceeded|"
                 rb"(?:status|http|response)[^0-9]{0,24}5\d\d\b", line, re.I):
        return "network"


def watch(stream, failure):
    # No raw log passthrough or persistence, even on authentication failures.
    for line in stream:
        kind = inspect_line(line)
        if kind:
            failure.append("出现计费或额度信号，已中止。" if kind == "billing" else "鉴权、网络或上游异常，已中止。")
            return


def ready(directory):
    try:
        url = (directory / "health.url").read_text().strip()
        m = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})/?", url)
        if not m or not 0 < int(m[1]) < 65536:
            return False
        conn = http.client.HTTPConnection("127.0.0.1", int(m[1]), timeout=.6)
        try:
            conn.request("GET", "/readyz")
            return conn.getresponse().status == 200
        finally:
            conn.close()
    except (OSError, http.client.HTTPException):
        return False


def serve(directory, path, cfg, stop, *, personal=False):
    args = [CLIENT, "run", "--profile-file", path, "--health.url-file", directory / "health.url",
            "--mcp.stdio-send-initialized-notification", "--control-plane.initial-poll-timeout", "3s",
            "--control-plane.max-inflight", "2", "--mcp.max-concurrent-requests", "2",
            "--log.format", "json", "--log.level", "info"]
    env = dict(CLEAN, HOME=str(directory), NO_PROXY="127.0.0.1,localhost")
    if cfg["https_proxy"]:
        env["HTTPS_PROXY"] = cfg["https_proxy"]
    env["CONTROL_PLANE_API_KEY"] = credential(stop)
    if stop.exists():
        return
    if personal:
        from mcp_server.tunnel import real_channel
        real_channel.verify_scope(directory, cfg, env)
        if stop.exists():
            return
    started = time.monotonic()
    proc = subprocess.Popen(args, env=env, cwd=directory, start_new_session=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    del env["CONTROL_PLANE_API_KEY"]
    failure = []
    try:
        reader = threading.Thread(target=watch, args=(proc.stdout, failure), daemon=True)
        reader.start()
        last_ready = None
        next_probe = started
        counts = (0, 0)
        while time.monotonic() - started < SECONDS and not stop.exists():
            if failure:
                raise Failure(failure[0])
            if proc.poll() is not None:
                reader.join(timeout=.5)
                raise Failure(failure[0] if failure else "客户端提前退出。")
            now = time.monotonic()
            if now >= next_probe:
                online = real_channel.polled(directory, proc.pid) if personal else ready(directory)
                if online != last_ready:
                    message = ("本地广度客户端就绪。仅批准本人刚发起的请求，最长 10 分钟。"
                               if personal else "本地就绪，请在 ChatGPT 验证 AStock Mock。仅模拟，最长 10 分钟。")
                    if personal and (directory / "receipt").exists():
                        message = "astock-real 收盘核验就绪。仅批准本人刚发起的请求，不传统计数字，最长 10 分钟。"
                    print(message if online else "正在等待本地就绪…", flush=True)
                    last_ready = online
                if not online and now - started >= 45:
                    raise Failure("客户端未就绪。")
                next_probe = now + 2
            marker = directory / "calls"
            approved = directory / "confirmed"
            if personal and approved.exists() and approved.stat().st_size != counts[0]:
                counts = (approved.stat().st_size, 0)
                print(f"经本人批准的归档核验结果已生成 {counts[0]} 次。", flush=True)
            if not personal and marker.exists():
                data = marker.read_bytes()
                current = data.count(b"M"), data.count(b"Q")
                if current != counts:
                    counts = current
                    print(f"MOCK 成功次数  市场 {counts[0]}  行情 {counts[1]}", flush=True)
            time.sleep(.25)
    finally:
        terminate(proc)
        proc.stdout.close()
        print("已关闭 astock-real 客户端。" if personal else "已关闭本次 MOCK 客户端。", flush=True)


def locked(handle):
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True


@contextmanager
def single_client():
    # The per-channel locks allow independent stop requests. Also serialize
    # starts across both channels while Keychain approval is still pending.
    with (STATE / "client.lock").open("a") as handle:
        if locked(handle) or subprocess.run(
                ["/usr/bin/pgrep", "-x", "tunnel-client"], env=CLEAN,
                capture_output=True, timeout=4).returncode != 1:
            raise Failure("已有客户端或无法确认，未建立额外连接。")
        yield


def control(action):
    private(STATE, True)
    with (STATE / "mock.lock").open("a") as lock:
        active = locked(lock)
        stop = STATE / "stop"
        if action == "stop":
            if active:
                stop.touch(mode=0o600)
                for _ in range(120):
                    if not locked(lock):
                        break
                    time.sleep(.15)
                else:
                    raise Failure("已发出停止请求，尚未确认退出。请检查启动窗口。")
            print("本脚本管理的 MOCK 隧道已停止。")
            return
        if active:
            raise Failure("已有本地 MOCK 实例运行，未启动第二个实例。")
        stop.unlink(missing_ok=True)
        cfg = preflight()
        with tempfile.TemporaryDirectory(dir=STATE) as tmp:
            directory = Path(tmp)
            path = profile(directory, cfg)
            if action == "check":
                print("本机配置检查通过。未读钥匙串，未联网。")
                return
            with single_client():
                serve(directory, path, cfg, stop)


def interrupt(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "stop", "check"))
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, interrupt)
    try:
        control(parser.parse_args().action)
    except KeyboardInterrupt:
        sys.exit(130)
    except Failure as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, subprocess.SubprocessError):
        sys.exit("操作失败，请检查本地配置、文件权限和客户端版本。")
