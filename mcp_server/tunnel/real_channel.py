"""Single private ChatGPT transport. Probing it never loads a financial tool."""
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
import threading
import time

HERE = Path(__file__).resolve()
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parents[2]))

from mcp_server.tunnel import control

NAME = "astock-real"


class TemporaryNetworkError(control.Failure):
    """Only transport failures are eligible for automatic retry."""


def config(mock_id):
    path = control.STATE / "real.json"
    control.private(path.parent, True)
    control.private(path)
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(cfg, dict) or set(cfg) != {"name", "tunnel_id", "https_proxy"}
            or cfg["name"] != NAME or not isinstance(cfg["tunnel_id"], str)
            or not re.fullmatch(r"tunnel_[0-9a-f]{32}", cfg["tunnel_id"])
            or cfg["tunnel_id"] == mock_id
            or cfg["https_proxy"] not in ("", "http://127.0.0.1:7897")):
        raise control.Failure("请核对独立的 astock-real 配置，禁止复用 MOCK ID。")
    return cfg


def metadata(directory, env, tunnel_id, expected_name):
    result = subprocess.run([control.CLIENT, "admin", "--json", "tunnels", "get", tunnel_id],
                            cwd=directory, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=12)
    failures = {control.inspect_line(line) for line in result.stderr.splitlines()} - {None}
    if failures == {"network"}:
        raise TemporaryNetworkError("网络不可用。")
    if failures or result.returncode:
        raise control.Failure("Tunnel Read 鉴权或额度未确认，未启动轮询。")
    obj = json.loads(result.stdout)
    if isinstance(obj, dict) and isinstance(obj.get("tunnel"), dict):
        obj = obj["tunnel"]
    if (not isinstance(obj, dict) or obj.get("name") != expected_name
            or obj.get("id", obj.get("tunnel_id")) != tunnel_id):
        raise control.Failure("控制台名称或 ID 未通过校验。")
    scope = []
    for field in ("organization_ids", "workspace_ids"):
        values = obj.get(field)
        if not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str) or not values[0]:
            raise control.Failure("无法确认唯一组织及工作区，未启用工具。")
        scope.append(values[0])
    return tuple(scope)


def verify_scope(directory, cfg, env):
    mock_id = control.settings()["tunnel_id"]
    if config(mock_id) != cfg:
        raise control.Failure("隧道配置发生变化。")
    target = metadata(directory, env, cfg["tunnel_id"], NAME)
    original = metadata(directory, env, mock_id, "astock-agent")
    if target != original:
        raise control.Failure("工作区或组织与原个人范围不同。")
    print("Read 通过，独立 ID、名称、唯一组织及工作区已核对。", flush=True)


def polled(directory, pid):
    # /readyz alone does not prove the control plane accepted a poll.
    if not control.ready(directory):
        return False
    result = subprocess.run([control.CLIENT, "health", "--url-file", directory / "health.url",
                             "--pid", str(pid), "--require-control-plane-poll"],
                            cwd=directory, env=dict(control.CLEAN, HOME=str(directory)),
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=3)
    return result.returncode == 0


def probe(directory, cfg, stop):
    if not all(re.fullmatch(r"[/A-Za-z0-9_.-]+", str(p)) for p in (control.PYTHON, HERE)):
        raise control.Failure("请检查项目路径。")
    cmd = f"/usr/bin/env -i PATH=/usr/bin:/bin {control.PYTHON} -I -B {HERE} empty"
    path = control.stdio_profile(directory, cfg, cmd, NAME)
    env = dict(control.CLEAN, HOME=str(directory), NO_PROXY="127.0.0.1,localhost")
    if cfg["https_proxy"]:
        env["HTTPS_PROXY"] = cfg["https_proxy"]
    env["CONTROL_PLANE_API_KEY"] = control.credential(stop)
    try:
        if stop.exists():
            raise control.Failure("核验已取消。")
        verify_scope(directory, cfg, env)
        if stop.exists() or config(control.settings()["tunnel_id"]) != cfg:
            raise control.Failure("核验已取消或配置变更。")
        args = [control.CLIENT, "run", "--profile-file", path, "--health.url-file", directory/"health.url",
                "--control-plane.initial-poll-timeout", "3s", "--control-plane.max-inflight", "1",
                "--log.format", "json", "--log.level", "info"]
        proc = subprocess.Popen(args, env=env, cwd=directory, start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    finally:
        del env["CONTROL_PLANE_API_KEY"]
    failures = []
    try:
        reader = threading.Thread(target=control.watch, args=(proc.stdout, failures), daemon=True)
        reader.start()
        until = time.monotonic() + 20
        while not stop.exists() and time.monotonic() < until and proc.poll() is None:
            if failures:
                break
            if polled(directory, proc.pid) and not failures and not stop.exists() and proc.poll() is None:
                print("Use 通过，官方客户端已完成成功轮询。工具数为 0。")
                return
            time.sleep(.25)
        raise control.Failure(failures[0] if failures else "未确认成功轮询，Use 待核实。")
    finally:
        control.terminate(proc)
        proc.stdout.close()
        print("本次验证客户端已退出。")


def main():
    mock = control.preflight()
    cfg = config(mock["tunnel_id"])
    stop = control.STATE / "real.stop"
    with (control.STATE / "real.lock").open("a") as handle:
        if control.locked(handle):
            raise control.Failure("已有 astock-real 进程。")
        stop.unlink(missing_ok=True)
        with control.single_client(), tempfile.TemporaryDirectory(dir=control.STATE) as tmp:
            probe(Path(tmp), cfg, stop)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.argv[1:] == ["empty"] and "CONTROL_PLANE_API_KEY" not in os.environ:
        from mcp.server.mcpserver import MCPServer
        MCPServer(NAME).run(transport="stdio")
    elif sys.argv[1:] == ["probe"]:
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, control.interrupt)
        try:
            main()
        except control.Failure as exc:
            sys.exit(str(exc))
        except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt):
            sys.exit("验证未完成。未输出凭证、配置或原始日志。")
    else:
        sys.exit("请显式指定 probe 进行限时权限验证。")
