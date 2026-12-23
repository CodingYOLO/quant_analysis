"""Optional eight-file release. Never upload, enable or modify the six-file payload."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile

if __package__:
    from . import prepare_mcp_v2 as v2
else:
    import prepare_mcp_v2 as v2

EXTRA = ("mcp_server/context_cache.py", "mcp_server/context_contract.py")
HANDLER = "mcp_server/v2_readonly.py"
SCREEN = "mcp_server/v2_screen.py"
NEW = (*v2.NEW, *EXTRA)
BASELINE = v2.BASELINE
DEPENDENCIES = {
    "app/factors/theme_wide.py": "5abcce31833710e7112db04481578a939b85cd9fa8473f9b523cbf28d7648068",
    "app/strategy/lhb_inst.py": "4212fa33f6f4d48b6f174e505e5ba79b375193c975006e252afc9ab52a1434f4",
    "app/strategy/index_board.py": "61fd0f79871ef7c3f74a8be75b32c6dfb51e3009f606fc66e9b9dc504d777630",
    "app/strategy/sector_attribution.py": "52a58b6e66998b6db8a07d7058fdef90e36cfe0bdece4af8dff92f83b02afdf8",
}
TARGET = {**v2.TARGET,
    SCREEN: "3b6e8d0eefe1b2b7dc9254d2bbfcc6bc54f2055162ac1f6b2e75d2d714a078cf",
    HANDLER: "a46c9d7891ba7292555b02361e73e1363248c3b13f7a87b91be6e1b21ed8211c",
    EXTRA[0]: "9cb1b69c68c872382d42e26ab4fd5a837cb624fba8e9a55abf3be64d56472587",
    EXTRA[1]: "b692f5c6842f8b7d7b0c7495d19e6b410e1ba4acd9bf052537df8d8ddc1a2b1d",
}


def _candidate():
    files = v2.assemble()
    for name in EXTRA:
        path = v2.ROOT / name
        if path.resolve(strict=True) != path:
            raise ValueError("Redirected candidate")
        files[name] = path.read_bytes()
    # Reuse authentication, worker, cooldown, timeouts and both revocation checks.
    raw = v2.patch(files[HANDLER], "from mcp_server import batch_policy,",
                   "from mcp_server import context_contract\nfrom mcp_server import batch_policy,")
    raw = v2.patch(raw, "    from app.strategy.realtime_hub import _is_a_stock",
                   "    from mcp_server.context_cache import verify_equities")
    raw = v2.patch(raw, "code[:6].isdigit() and _is_a_stock(code)", "code[:6].isdigit()")
    raw = v2.patch(raw, "        _require(len(amounts)>=4000",
                   "        verify_equities(cache,codes,stamp,now,files)\n        _require(len(amounts)>=4000")
    files[SCREEN] = v2.patch(files[SCREEN], r'''    from app.strategy.realtime_hub import _is_a_stock
    if not all(type(code) is str and re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)",code)
               and _is_a_stock(code) for code in data.ts_code):
        raise ValueError("Invalid security universe")
    result = filter_frame(data,**options)''', '''    from mcp_server.context_cache import verify_equities
    from mcp_server.closed_research import _version
    seen = {}
    verify_equities(cache,data.ts_code,day,now,seen)
    result = filter_frame(data,**options)
    if seen:
        if any(_version(p,4<<20) != version for p,version in seen.items()):
            raise ValueError("Listing changed during scan")
        result["listed_gem_verified"] = True''')
    raw = v2.patch(raw, "contract.SCOPES,POLICY", "context_contract.SCOPES,POLICY")
    if raw.count(b"contract.request(kind,args)") != 2:
        raise ValueError("Request guard changed")
    raw = raw.replace(b"contract.request(kind,args)", b"context_contract.request(kind,args)")
    raw = v2.patch(raw, '    if kind=="scan":', '''    if kind=="context":
        from mcp_server import context_cache
        data,generated=context_cache.read(cache,day,now,args["parts"])
    elif kind=="scan":''')
    raw = v2.patch(raw, '("scan","study","volume","tail","rotation")',
                   '("scan","study","volume","tail","rotation","context")')
    raw = v2.patch(raw, 'multi={"scan":', 'multi={"context":{"parts"},"scan":')
    files[HANDLER] = v2.patch(raw, 'single={"scan":', 'single={"context":set(),"scan":')
    return files


def assemble():
    files = _candidate()
    if {name: sha256(raw).hexdigest() for name, raw in files.items()} != TARGET:
        raise ValueError("Review changed overlay before staging")
    for name, expected in DEPENDENCIES.items():
        if sha256((v2.ROOT/name).read_bytes()).hexdigest() != expected:
            raise ValueError("Review changed website dependency")
    for name, raw in files.items():
        compile(raw, name, "exec")
    return files


def stage():
    payload = assemble()
    directory = Path(tempfile.mkdtemp(prefix="astock-context-"))
    for name, raw in payload.items():
        path = directory / "payload" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(raw)
        if sha256(path.read_bytes()).hexdigest() != TARGET[name]:
            raise ValueError("Staging verification failed")
    manifest = dict(local_candidate_only=True, requires_separate_approval=True,
                    baseline=BASELINE, extra_dependencies=DEPENDENCIES,
                    replace=sorted(set(payload) & BASELINE.keys()),
                    require_absent=sorted(NEW), payload=TARGET, initial_additions=[])
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True)+"\n")
    return directory


if __name__ == "__main__":
    print(stage())
