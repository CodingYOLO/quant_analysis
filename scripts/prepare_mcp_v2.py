"""Build a reviewable local-only overlay against the exact research release."""
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

if __package__:
    from . import prepare_mcp_research as v1
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import prepare_mcp_research as v1

ROOT = v1.prior.ROOT
ROUTER = v1.prior.ROUTER
CLOSED = "mcp_server/closed_research.py"
BASELINE = {**v1.BASE, **v1.TARGET}
NEW = tuple("mcp_server/" + f + ".py" for f in
            ("stock_study", "v2_request", "v2_screen", "v2_readonly"))


TARGET = {
    "mcp_server/closed_research.py": "1516db897a263ae678cbba63d2bddc02ae74b3f406d85a274f2eec5e9524372b",
    "app/web/mcp_readonly.py": "dc9a78477a9ea58fed8242dd3b71efd04a665efa16d376e6a607f65165550c21",
    "mcp_server/stock_study.py": "14a317397dc9e259d5c7010cf38dd68340a4a214eeb5ee8786aa9d76f28e4602",
    "mcp_server/v2_request.py": "f58c3a21454a1ecbef31bee1f816845f7df36f358d45dedb1443c194da58f6ee",
    "mcp_server/v2_screen.py": "e417f2779d3955dd825d14d550a7f227243c82ba8b013051689af1911f8f0e00",
    "mcp_server/v2_readonly.py": "f9ca7e5d2411ce9bb170854a17f825edcd72237d7575e2c819cef1cac3d6458d",
}


def patch(raw, old, new):
    if raw.count(old.encode()) != 1:
        raise ValueError("V1 integration point changed")
    return raw.replace(old.encode(), new.encode())


def assemble():
    current = v1.prior.assemble(target=v1.TARGET, ceiling=v1.CEILING)
    # Keep the original default path and all six handlers. The callback is supplied
    # only by the authenticated distribution read, never by user parameters.
    raw = patch(current[CLOSED], "rows, sample):", "rows, sample, *, summarize=None):")
    raw = patch(raw, "scopes, *, now, mock=False):", "scopes, *, now, mock=False, summarize=None):")
    raw = patch(raw, "_rotation(folder, day, rows, sample)",
                "_rotation(folder, day, rows, sample, summarize=summarize)")
    raw = patch(raw, "    # Rank gains", """    if summarize is not None:
        return summarize(at, old, change)
    # Rank gains""")
    payload = {CLOSED: raw, ROUTER: patch(current[ROUTER], "    return router\n",
                    """    from mcp_server.v2_readonly import install as mount_v2
    mount_v2(router, read, active, _cache_dir)
    return router
""")}
    for name in NEW:
        path = ROOT / name
        if path.resolve(strict=True) != path:
            raise ValueError("Redirected input")
        payload[name] = path.read_bytes()
    if {name:sha256(data).hexdigest() for name,data in payload.items()} != TARGET:
        raise ValueError("Changed candidate needs review before staging")
    for name, raw in payload.items():
        compile(raw, name, "exec")
    return payload


def stage():
    payload = assemble()
    directory = Path(tempfile.mkdtemp(prefix="astock-v2-"))
    digests = {}
    for name, raw in payload.items():
        path = directory / "payload" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(raw)
        if path.read_bytes() != raw:
            raise ValueError("Staging verification failed")
        digests[name] = sha256(raw).hexdigest()
    manifest = dict(local_candidate_only=True, requires_separate_approval=True,
                    baseline=BASELINE, replace=sorted(set(payload) & BASELINE.keys()),
                    require_absent=sorted(NEW), payload=digests, initial_additions=[])
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True)+"\n")
    return directory


if __name__ == "__main__":
    os.umask(0o077)
    print(stage())
