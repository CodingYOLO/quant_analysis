"""Owner-initiated archive checks. The MCP child never receives financial rows or totals."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
import subprocess
import threading
import time

from mcp_server.p0_preview import SHANGHAI
from mcp_server.tunnel import control

# Only send these reviewed, pure projection/validation modules to the site's
# existing interpreter on stdin. Nothing in a tool call can affect this command.
SOURCES = {
    "close_breadth": "8c9234c6329964a5a698da60458648cb436e070663a0b548e60adc5d168e0ac6",
    "verify_breadth": "27d7c903a2c0ee9aaf70b21676612d397c3461c5e046778e91ef42c626517ca5",
}
CHECK = """
import sys, types, json, contextlib, io
from datetime import datetime
from pathlib import Path
with contextlib.redirect_stdout(io.StringIO()):
    for key, source in sources.items():
        name = 'mcp_server.' + key
        module = types.ModuleType(name)
        sys.modules[name] = module
        exec(compile(source, name, 'exec'), module.__dict__)
    from mcp_server.close_breadth import SHANGHAI, read_close, project_close
    from mcp_server.verify_breadth import compare_close
    now = datetime.now(SHANGHAI)
    cache = Path('data_cache')
    cutoff = now
    if latest:
        from mcp_server.factor_screen_preview import cached_session
        opened, day = cached_session(cache, now)
        if opened is None or not day:
            raise SystemExit(2)
        # Historical replay is evaluated at the end of its own session day.
        end = datetime.strptime(day, '%Y%m%d').replace(hour=23, minute=59, second=59,
                                                      microsecond=999999, tzinfo=SHANGHAI)
        if end.date() > now.date():
            raise SystemExit(2)
        cutoff = min(now, end)
    archive = read_close(cache, now=cutoff)
    projection = project_close(archive, now=cutoff)
    if compare_close(archive, projection, now=cutoff) != 'match':
        raise SystemExit(2)
    verified = datetime.now(SHANGHAI)
    if verified.date() != now.date() or (latest and cached_session(cache, verified)[1] != day):
        raise SystemExit(2)
    receipt = [archive['trade_date'], archive['as_of'], archive['saved_at'],
               verified.isoformat(timespec='seconds')]
print(json.dumps(receipt))
"""


def check_script(*, latest=False):
    sources = {}
    for name, digest in SOURCES.items():
        path = control.ROOT / "mcp_server" / (name + ".py")
        data = path.read_bytes()
        if path.is_symlink() or hashlib.sha256(data).hexdigest() != digest:
            raise control.Failure("归档校验代码指纹变化，请先审阅。")
        sources[name] = data.decode("utf-8")
    return ("latest = " + str(latest is True) + "\nsources = " + repr(sources) + "\n" + CHECK).encode()


def collect(*, latest=False):
    """Fixed operation only, after local approval or explicit legacy foreground launch."""
    if "CONTROL_PLANE_API_KEY" in os.environ:
        raise control.Failure("归档核验环境未隔离。")
    from mcp_server.ssh_tunnel import SITE_TARGET
    args = ["/usr/bin/ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
            "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
            "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no", SITE_TARGET,
            "cd ~/astock-agent && OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 "
            "ARROW_NUM_THREADS=1 .venv/bin/python -B -"]
    result = subprocess.run(args, input=check_script(latest=latest), capture_output=True, timeout=18,
                            env=dict(control.CLEAN, HOME=str(control.HOME)))
    if result.returncode or len(result.stdout) > 128:
        raise control.Failure("当日归档核验未通过，未启动插件。")
    times = json.loads(result.stdout)
    report(times, datetime.now(SHANGHAI), latest=latest)
    return times


def report(times, now, *, latest=False):
    """Emit only operational timestamps, freshly constructed labels and verification state."""
    if (type(times) is not list or len(times) != 4 or not all(type(t) is str for t in times)
            or now.utcoffset() is None):
        raise ValueError("Invalid receipt")
    day, sample, saved, checked = times
    now = now.astimezone(SHANGHAI)
    stamp = datetime.fromisoformat(checked).astimezone(SHANGHAI)
    session = datetime.strptime(day, "%Y-%m-%d").date()
    historical = session < now.date()
    if (stamp.isoformat(timespec="seconds") != checked or day != session.isoformat()
            or stamp.date() != now.date() or session > now.date() or session.weekday() > 4
            or (historical and (not latest or (now.date() - session).days > 31))
            or (not historical and (stamp.hour, stamp.minute) < (15, 2))
            or not 0 <= (now - stamp).total_seconds() <= 900):
        raise ValueError("Invalid verification time")
    def parse(value):
        t = datetime.fromisoformat(day + "T" + value).replace(tzinfo=SHANGHAI)
        if t.hour != 15 or t.strftime("%H:%M:%S") != value:
            raise ValueError("Invalid closing timestamp")
        return t
    origin, stored = parse(sample), parse(saved)
    if not origin <= stored <= stamp or (stored - origin).total_seconds() > 300:
        raise ValueError("Unverified sample")
    return dict(data_kind="SITE_ARCHIVE_CHECK", source="astock-agent 网站收盘回放与尾盘归档",
                archive_verified=True, trade_date=day, market_state="after_close",
                as_of=origin.isoformat(), archived_board_at=stored.isoformat(),
                verified_at=checked, live=False, official_close=False, available=False,
                historical=historical,
                notice=("上一已收盘交易日的历史归档。" if historical else "当日已收盘归档。") +
                       "网站内已核对，非实时。当前只返回核验状态和时点，"
                       "未获确认可向外部模型传输涨跌家数、占比或样本量。"
                       "请在网站「实时盯盘」的收盘回放查看。不可推断强弱、覆盖率或补数。")


def build(times, approve, mark):
    from mcp.server.mcpserver.exceptions import ToolError
    attempts = []

    def query():
        if not admit(attempts, time.monotonic()):
            raise ToolError("本次窗口请求受限，勿重试")
        try:
            report(times, datetime.now(SHANGHAI))
            if approve() is not True:
                raise PermissionError
            body = report(times, datetime.now(SHANGHAI))
            mark()
            return body
        except Exception:
            raise ToolError("未获本人确认或归档核验已失效。无可用数字，勿重试。") from None
    return server_for(query)


def server_for(query):
    from mcp_server.breadth_only import _BreadthServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp_types import ToolAnnotations

    server = _BreadthServer("astock-real", instructions=(
        "仅在本人询问 A 股盘后市场广度或今日收盘归档时使用。标明交易日、北京时间、"
        "已收盘及非实时。archive_verified 仅表示网站内核验通过，available=false 表示未提供"
        "统计数字。不得把缺失解释成零，不补数，不推断强弱。拒绝或超时后不要自动重试。"))
    guard = threading.Lock()

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def get_market_overview() -> dict:
        """本人确认后查询 A 股网站当日收盘归档核验结果及时间。当前不提供涨跌数字或实时行情。"""
        if not guard.acquire(blocking=False):
            raise ToolError("已有请求，勿重试")
        try:
            return query()
        finally:
            guard.release()
    return server


def admit(history, stamp):
    """Reserve an attempt before prompting. Refusals also count."""
    history[:] = [t for t in history if stamp - t < 300]
    if len(history) >= 6 or (history and stamp - history[-1] < 5):
        return False
    history.append(stamp)
    return True
