"""Stage only the two close files locally. No network, site writes or activation."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HUB = "app/strategy/realtime_hub.py"
TAIL = "app/strategy/tail_archive.py"
BEFORE = {
    HUB: "a11eb4a896b159ac23d3d765b381455a024b6be5cec9f7d46c786be45cd61187",
    TAIL: "5fc13ae4cc20edc02ced552305c24147d530d9fe260d4e6a318a34d91be26913",
}
AFTER = {
    HUB: "45afd395abaadb0f2aa3eefed010a9a214de42b8b77ddf89ced498ecc4cd5aa1",
    TAIL: "45e5bbd126d13fc7bd6e3292b669f0721a998e9775ac91746b04b1747f4f851b",
}
LOCAL = {**AFTER, HUB: "8961dc302ea1d0752b163443cd88f12a948359c3644b06ecf6456e02853379ec"}


def assemble(root=ROOT):
    payload = {}
    for name, expected in LOCAL.items():
        path = root / name
        if path.resolve(strict=True) != path:
            raise ValueError("Redirected input")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != expected:
            raise ValueError("Unreviewed local input: " + name)
        if name == HUB:
            # Same hook as prepare_mcp_signals. Production already has it, the source tree does not.
            anchor = b"    _BREADTH_HISTORY.append((now, breadth))"
            if raw.count(anchor) != 1 or b"from mcp_server.v34_window import capture" in raw:
                raise ValueError("Unrecognized history hook")
            raw = raw.replace(anchor, anchor + b'''
    try:
        from mcp_server.v34_window import capture
        capture()
    except Exception:
        logger.warning("Optional MCP window unavailable")''')
        if sha256(raw).hexdigest() != AFTER[name]:
            raise ValueError("Close payload drift: " + name)
        compile(raw, name, "exec")
        payload[name] = raw
    return payload


def stage():
    payload = assemble()
    folder = Path(tempfile.mkdtemp(prefix="astock-close-pair-"))
    for name, raw in payload.items():
        p = folder / "payload" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("xb") as f:
            f.write(raw)
        if sha256(p.read_bytes()).hexdigest() != AFTER[name]:
            raise ValueError("Staging mismatch")
    manifest = dict(before=BEFORE, after=AFTER, requires_separate_approval=True, replace=sorted(payload))
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return folder


if __name__ == "__main__":
    print(stage())
