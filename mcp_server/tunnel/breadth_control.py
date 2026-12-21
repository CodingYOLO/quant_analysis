"""Mac only. Separate STDIO tunnel, authenticate the Mac owner before each market read."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mcp_server.tunnel import control
from mcp_server.v1 import ENABLED

HERE = Path(__file__).resolve()
EXAMPLE = HERE.with_name("breadth.example.json")
LOCAL = control.STATE / "breadth.json"


def read_config(path):
    control.private(path.parent, True)
    control.private(path)
    cfg = json.loads(path.read_text(encoding="utf-8"))
    template = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    if (not isinstance(cfg, dict) or cfg.keys() != template.keys()
            or any(type(cfg[k]) is not type(v) for k, v in template.items())
            or cfg["https_proxy"] not in ("", "http://127.0.0.1:7897")):
        raise control.Failure("广度配置格式错误。")
    return cfg


def authorized(cfg, mock_id):
    if not re.fullmatch(r"tunnel_[0-9a-f]{32}", cfg["tunnel_id"]) or cfg["tunnel_id"] == mock_id:
        raise control.Failure("必须使用独立的个人广度 Tunnel，禁止复用 MOCK ID。")
    if ENABLED != {"market"} or cfg["enabled"] is not True:
        raise control.Failure("真实广度尚未获准启用。")


def compile_helper(directory):
    binary = directory / "approve"
    subprocess.run(["/usr/bin/swiftc", "-module-cache-path", directory / "modules",
                    HERE.with_name("approve_breadth.swift"), "-o", binary],
                   capture_output=True, check=True, timeout=90, env=dict(control.CLEAN, HOME=str(control.HOME)))
    binary.chmod(0o700)
    subprocess.run([binary, "--check"], capture_output=True, check=True, timeout=5)
    return binary


def confirm(binary, *, offline=False):
    control.private(binary)
    try:
        code = subprocess.run([binary, "--test" if offline else "--once"], timeout=55 if offline else 26,
                              stdin=subprocess.DEVNULL, capture_output=True,
                              env=dict(control.CLEAN, HOME=str(control.HOME))).returncode
        if offline and code:
            print({2:"系统无法验证本机用户", 3:"等待身份验证超时", 4:"当前进程无法交互",
                   5:"用户取消", 6:"系统中止"}.get(code, "系统验证失败"))
        return code == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


class OwnerRead:
    """Deliberately expose a single method to the tool. No approval caching."""
    def __init__(self, access, approve):
        self.access = access
        self.approve = approve

    def market(self):
        if self.approve() is not True:
            raise PermissionError("Local approval denied")
        try:
            return self.access.market()
        finally:
            self.access.close()


def child(directory):
    # The control-plane secret must never be inherited by the MCP process.
    if "CONTROL_PLANE_API_KEY" in os.environ or directory.parent != control.STATE:
        raise control.Failure("子进程隔离不符合要求。")
    control.private(directory, True)
    cfg = read_config(LOCAL)
    authorized(cfg, control.settings()["tunnel_id"])
    from mcp_server.breadth_only import build_breadth_server
    from mcp_server.ssh_tunnel import ManagedRealAccess

    def approve():
        if not confirm(directory / "approve"):
            return False
        # Check for revocation after the system dialog and before opening SSH.
        return not (control.STATE / "breadth.stop").exists() and read_config(LOCAL) == cfg

    access = OwnerRead(ManagedRealAccess(), approve)
    server = build_breadth_server(access, features=ENABLED, allow_close=cfg["archive_enabled"])
    server.run(transport="stdio")


def profile(directory, cfg):
    if not all(re.fullmatch(r"[/A-Za-z0-9_.-]+", str(p)) for p in (control.PYTHON, HERE, directory)):
        raise control.Failure("请检查项目路径。")
    command = f"/usr/bin/env -i PATH=/usr/bin:/bin {control.PYTHON} -I -B {HERE} child {directory}"
    return control.stdio_profile(directory, cfg, command, "breadth")


def main(action):
    if action not in ("start", "stop", "check", "test-owner"):
        raise control.Failure("未知操作。")
    control.private(control.STATE, True)
    stop = control.STATE / "breadth.stop"
    with (control.STATE / "breadth.lock").open("a") as handle:
        busy = control.locked(handle)
        if action == "stop":
            if busy:
                stop.touch(mode=0o600)
            print("已请求停止广度连接。" if busy else "没有广度连接。")
            return
        if busy:
            raise control.Failure("已有广度进程。")
        cfg = read_config(LOCAL)
        mock_id = control.preflight()["tunnel_id"]
        if action == "start":
            authorized(cfg, mock_id)
        with tempfile.TemporaryDirectory(dir=control.STATE) as tmp:
            directory = Path(tmp)
            helper = compile_helper(directory)
            if action == "test-owner":
                if not confirm(helper, offline=True):
                    raise control.Failure("本人认证未通过，未联网。")
                print("本人认证通过。未读取金融数据，未联网。")
                return
            if action == "check":
                # Placeholder used only to check the official client's offline template.
                profile(directory, {**cfg, "tunnel_id":"tunnel_"+"0"*32})
                print("本机组件与临时模板通过，未读取钥匙串，未联网。")
                authorized(cfg, mock_id)
                return
            if subprocess.run(["/usr/bin/pgrep","-x","tunnel-client"], env=control.CLEAN,
                              capture_output=True, timeout=4).returncode != 1:
                raise control.Failure("已有客户端或无法确认，未建立额外连接。")
            stop.unlink(missing_ok=True)
            path = profile(directory, cfg)
            control.serve(directory, path, cfg, stop, personal=True)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    for sig in (signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig, control.interrupt)
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "child":
            child(Path(sys.argv[2]))
        else:
            main(sys.argv[1] if len(sys.argv) == 2 else "check")
    except control.Failure as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("组件核验或启动失败，未输出配置及日志。") from None
