"""Local staging only. Never import Web startup or modify the checkout."""
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "app/web/main.py", "app/data/fullpush/snapshot.py", "app/strategy/trade_calendar.py",
    "app/web/mcp_readonly.py", "mcp_server/p0_preview.py", "mcp_server/factor_screen_preview.py",
    "mcp_server/v1.py", "mcp_server/freshness.py",
)


def test_eight_file_market_candidate_imports_only_staged_modules(tmp_path):
    for relative in FILES:
        content = (ROOT / relative).read_bytes()
        if relative == "mcp_server/v1.py":
            marker = b"ENABLED: frozenset[str] = frozenset()"
            assert content.count(marker) == 1
            content = content.replace(marker, b'ENABLED: frozenset[str] = frozenset({"market"})')
        path = tmp_path / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(content)
        compile(content, relative, "exec")
    script = """
import sys
from pathlib import Path
stage, checkout = map(Path, sys.argv[1:])
# Editable installs may still add the checkout under isolated Python (-I).
sys.path[:] = [str(stage)] + [p for p in sys.path if Path(p).resolve() != checkout]
from app.web.mcp_readonly import make_router
from mcp_server.v1 import ENABLED
assert ENABLED == {"market"}
for name in ("app.web.mcp_readonly", "mcp_server.v1", "mcp_server.p0_preview",
             "mcp_server.freshness"):
    assert Path(sys.modules[name].__file__).resolve().is_relative_to(stage)
router = make_router(lambda: "MOCK")
assert {(r.path, tuple(r.methods)) for r in router.routes} == {
    ("/api/mcp/status", ("GET",)), ("/api/mcp/market", ("GET",))}
assert "app.web.main" not in sys.modules
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script, str(tmp_path.resolve()),
                    str(ROOT.resolve())], cwd=tmp_path, check=True, timeout=15)
