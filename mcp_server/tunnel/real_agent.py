"""Install and control the current user's REAL LaunchAgent only."""
from __future__ import annotations

from datetime import datetime
import http.client
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mcp_server.tunnel import real_service as svc
from mcp_server.tunnel import control as c, owner_session

LABEL = "com.astockagent.real"
DOMAIN = f"gui/{os.getuid()}"
JOB = DOMAIN + "/" + LABEL
BASE = c.HOME / ".local" / "share" / "astock-real"
PLIST = c.HOME / "Library" / "LaunchAgents" / (LABEL + ".plist")
SAVED = BASE / (LABEL + ".plist")
MODULES = ("__init__.py", "p0_preview.py", "v1.py", "breadth_only.py", "close_breadth.py",
           "batch_output.py", "batch_policy.py", "macro_liquidity.py", "theme_contract.py", "v3_scenes.py", "v3_pool_contract.py",
           "v3_research_contract.py", "v3_research_tools.py", "v3_signal_contract.py",
           "v2_tools.py", "v2_request.py", "v2_contract.py", "v2_fields.json", "context_contract.py",
           "verify_breadth.py", "real_access.py", "ssh_tunnel.py", "freshness.py")
TUNNEL = ("control.py", "real_channel.py", "real_service.py", "owner_session.py", "archive_check.py",
          "breadth_control.py", "breadth.example.json", "observed_mock.py", "financial_tools.py")


def spec(root):
    return dict(Label=LABEL, RunAtLoad=True, KeepAlive={"SuccessfulExit": False},
                ThrottleInterval=30, ProcessType="Background", LimitLoadToSessionType="Aqua",
                ExitTimeOut=20, Umask=0o077, WorkingDirectory=str(root),
                ProgramArguments=[str(root/".venv-mcp/bin/python"), "-I", "-B",
                                  str(root/"mcp_server/tunnel/real_service.py"), "run"])


def prepare():
    # launchd has no implied Documents access. Stage an isolated, private local copy.
    c.preflight()
    svc.policy()
    svc.archive.check_script()
    BASE.mkdir(mode=0o700, exist_ok=True)
    c.private(BASE, True)
    if PLIST.exists() or PLIST.is_symlink() or loaded():
        raise c.Failure("请先禁用原常驻任务，再升级。")
    root = Path(tempfile.mkdtemp(prefix="release-", dir=BASE))
    # Only a reference. Never copy the project's credentials into a release.
    with (root/"project-root").open("x") as ref:
        os.fchmod(ref.fileno(), 0o600)
        ref.write(str(c.ROOT))
    target = root/"mcp_server"
    (target/"tunnel").mkdir(parents=True)
    for rel in [*MODULES, *("tunnel/" + x for x in TUNNEL)]:
        src = c.ROOT/"mcp_server"/rel
        if src.is_symlink() or not src.is_file():
            raise c.Failure("缺少本地运行组件。")
        shutil.copyfile(src, target/rel)
    venv = root/".venv-mcp"
    (venv/"bin").mkdir(parents=True)
    (venv/"bin/python").symlink_to(c.PYTHON.resolve(strict=True))
    shutil.copyfile(c.ROOT/".venv-mcp/pyvenv.cfg", venv/"pyvenv.cfg")
    shutil.copytree(c.ROOT/".venv-mcp/lib", venv/"lib",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        binary = svc.owner.compile_helper(Path(tmp))
        shutil.copy(binary, root/"approve")
    config = spec(root)
    # No SSH, Keychain access or OpenAI requests while preparing the release.
    subprocess.run([*config["ProgramArguments"][:3], "-c",
                    "import sys; sys.path.insert(0,'.'); import mcp_server.ssh_tunnel; "
                    "from mcp_server.tunnel import real_service as s; "
                    "s.c.preflight(); s.archive.check_script(); s.c.private(s.APPROVE); "
                    "s.build_service(resident=True)"],
                   cwd=root, env=dict(c.CLEAN, HOME=str(c.HOME)), timeout=20, check=True)
    with tempfile.NamedTemporaryFile(dir=BASE, delete=False) as f:
        plistlib.dump(config, f)
    os.replace(f.name, SAVED)
    print("常驻运行副本离线检查通过，尚未启动。")


def launch(*args):
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, timeout=30,
                          env=dict(c.CLEAN, HOME=str(c.HOME))).returncode


def loaded():
    return launch("print", JOB) == 0


def check(path):
    c.private(BASE, True)
    c.private(path)
    data = plistlib.loads(path.read_bytes())
    root = Path(data["WorkingDirectory"])
    if root.parent != BASE or not root.name.startswith("release-") or data != spec(root):
        raise c.Failure("任务定义不匹配，未操作。")
    c.private(root, True)


def stop():
    svc.PAUSED.touch(mode=0o600)
    # Don't signal an unrelated legacy or MOCK foreground session.
    if loaded():
        svc.STOP.touch(mode=0o600)
        if launch("bootout", JOB) and loaded():
            raise c.Failure("已阻止自动重启，退出尚未确认。")
        for _ in range(100):
            with (c.STATE/"real.lock").open("a") as lock:
                if not c.locked(lock) and not loaded():
                    break
            time.sleep(.2)
        else:
            raise c.Failure("服务仍在退出，请稍后查看状态。")
    svc.state("stopped")


def start(path):
    check(path)
    with (c.STATE/"real.lock").open("a") as lock:
        if c.locked(lock):
            raise c.Failure("已有 REAL 实例，请先查看状态。")
        with c.single_client():
            svc.policy()
    if loaded() and launch("bootout", JOB):
        raise c.Failure("原任务未退出。")
    svc.PAUSED.unlink(missing_ok=True)
    svc.state("starting")
    if launch("bootstrap", DOMAIN, str(path)):
        svc.PAUSED.touch(mode=0o600)
        raise c.Failure("launchd 启动失败，已禁止自动重试。")
    print("已请求启动，请查看 Mac 钥匙串提示及连接状态。")


def poll_age(pid):
    """The CLI's require-control-plane-poll checks first success, not recency."""
    for path in c.STATE.glob("resident-*/health.url"):
        try:
            c.private(path.parent, True)
            c.private(path)
            match = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})/?", path.read_text().strip())
            if not match or not 0 < int(match[1]) <= 65535:
                continue
            if not svc.channel.polled(path.parent, pid):
                continue
            conn = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=1)
            try:
                conn.request("GET", "/health?details=true")
                resp = conn.getresponse()
                if resp.status != 200:
                    continue
                body = json.loads(resp.read(65536))
                cp = body["components"]["control-plane"]
                if body["ready"] and cp["status"] == "ok":
                    return time.time() - datetime.fromisoformat(cp["observed_at"]).timestamp()
            finally:
                conn.close()
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, http.client.HTTPException):
            continue
    return None


def status():
    auto = PLIST.exists() and not svc.PAUSED.exists()
    print("登录自动运行", "开启" if auto else "暂停" if PLIST.exists() else "关闭")
    if not svc.STATUS.exists():
        print("尚无记录")
        return
    c.private(svc.STATUS)
    data = json.loads(svc.STATUS.read_bytes())
    label = data["state"]
    active = loaded()
    if label in ("online", "connecting", "retry", "keychain", "starting"):
        if not active:
            label = "stopped"
        elif label == "online" and not 0 <= time.time()-data["checked"] <= 40:
            label = "stale"
        elif label == "online":
            age = poll_age(data["pid"])
            if age is None or not 0 <= age < 90:
                label = "stale"
            else:
                print("最近控制端活动", round(age), "秒前")
    labels = {"online":"在线，已通过控制端轮询检查", "connecting":"正在连接",
              "retry":"网络重连中", "stopped":"已停止", "keychain":"等待钥匙串授权",
              "keychain_locked":"未读取钥匙串，解锁后请重新启动", "starting":"正在启动",
              "stale":"状态过期，尚未确认在线", "billing":"费用或额度信号，已暂停",
              "scope_or_auth":"工作区、鉴权或网络校验未通过", "auth_or_quota":"鉴权、证书或额度异常",
              "changed":"配置改变，已暂停", "busy":"已有实例", "configuration":"启动检查失败"}
    print("AStock Real", labels.get(label, "未知"))
    print("状态记录", time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(data["checked"])))
    try:
        reply = owner_session.exchange("status")
        if reply == "locked":
            print("Mac 已锁定或当前桌面不可用，未授权。")
            return
        match = re.fullmatch(r"status (30|60|240|480) ([0-9]{1,5})", reply)
        if not match:
            raise ValueError
        left = int(match[2])
        print("只读会话时长", match[1], "分钟")
        if left:
            print("已授权，预计到期", time.strftime("%H:%M:%S", time.localtime(time.time()+left)))
        else:
            print("未授权，下次查询时请在 Mac 验证。")
    except (OSError, ValueError, c.Failure):
        print("无法确认只读会话，检查常驻服务是否启动。")


def main(action):
    c.private(c.STATE, True)
    if action == "status":
        return status()
    if action == "revoke" or action in {f"duration {m}" for m in owner_session.DURATIONS}:
        try:
            if owner_session.exchange(action) != "ok":
                raise OSError
        except OSError:
            raise c.Failure("未确认撤销，请检查状态，必要时停止常驻服务。") from None
        if action != "revoke":
            print("已设置授权时长", action.split()[1], "分钟。")
        print("已撤销两个入口的只读授权，下一次查询需要重新验证。")
        return
    with (c.STATE/"resident.manage.lock").open("a") as lock:
        if c.locked(lock):
            raise c.Failure("另一项管理操作正在进行。")
        if action == "prepare":
            return prepare()
        exists = PLIST.exists() or PLIST.is_symlink()
        check(PLIST if exists else SAVED)
        if action in ("stop", "restart", "disable"):
            stop()
        if action == "disable" and exists:
            PLIST.unlink()
        if action in ("stop", "disable"):
            print("已停止，登录自启已禁用。" if action == "disable" else "已停止，手动启动前保持暂停。")
        elif action in ("start", "enable", "restart"):
            if action == "enable" and not exists:
                with os.fdopen(os.open(PLIST, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                    f.write(SAVED.read_bytes())
                exists = True
            start(PLIST if exists else SAVED)
        else:
            raise c.Failure("未知操作。")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        args = sys.argv[1:]
        if len(args) == 2 and args[0] == "duration":
            if args[1] not in {str(m) for m in owner_session.DURATIONS}:
                raise c.Failure("时长可选 30、60、240 或 480 分钟。")
            main("duration " + args[1])
        elif len(args) <= 1:
            main(args[0] if args else "status")
        else:
            raise c.Failure("请检查参数。")
    except c.Failure as exc:
        sys.exit(str(exc))
    except (OSError, KeyError, ValueError, subprocess.SubprocessError, plistlib.InvalidFileException):
        sys.exit("操作未完成，请检查本机权限、运行目录及服务状态。")
