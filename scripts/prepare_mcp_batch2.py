"""Build the four reviewed website files in a new private local staging area only."""
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ROUTER = "app/web/mcp_readonly.py"
BASE = {
    "app/web/main.py": "214d45f1c364e5da262049e603046c58993cca0c53a037dc3318b12d40cee97f",
    "app/data/fullpush/snapshot.py": "837f7efb8f34c1760fb669e827e7b5ca1f3bbd6166faf6c01fea704ec6223c84",
    "app/strategy/trade_calendar.py": "94c87f2e79601e539095b5197a7483d1fefd0cf91b65fc0e2fcad369e4c72d2e",
    "app/web/mcp_readonly.py": "2cf71db1a405a858ccf80c3dfb948a3541901514291b1612b39eddb1fd4e13ce",
    "mcp_server/p0_preview.py": "fa6a4b9fdbd008ba72c015d06cee8f429e15ba08c8f65ef3c710293837a1eb22",
    "mcp_server/factor_screen_preview.py": "78bdccb1c046c936c25d4564a52a5b5a696f4498e84065f61d34f50d0c31ba73",
    "mcp_server/v1.py": "b5b0e078ff9387f2fec1bd4b65829c7824c0a10eb9a3598b1352f7758866a0c1",
    "mcp_server/freshness.py": "f910fa6ab0136b2c214382f9b3eaaec74e8d3c19e2e8430ce0c367d450833347",
}
TARGET = {
    ROUTER: "8bcb3bcf6ac304b586ac0f575d9879724051bdbe0999840d291e570154c58fa4",
    "mcp_server/close_breadth.py": "8c9234c6329964a5a698da60458648cb436e070663a0b548e60adc5d168e0ac6",
    "mcp_server/batch_policy.py": "1631de916cae79fd81f9f214678041d26f8971bf7d75a4fe6b1f5f7273e4918d",
    "mcp_server/research_preview.py": "cc16dbf0e77297255111f5513276651a38eca7f85a8071d3f0e637ca2c3739b3",
}
CEILING = ("archive", "research", "concept", "flow", "quotes", "etf", "screen_count")


def assemble(*, target=TARGET, ceiling=CEILING):
    files = {}
    for name, digest in target.items():
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Missing or redirected input: {name}")
        raw = path.read_bytes()
        if name == ROUTER:
            needle = b"BATCH_MAX: frozenset[str] = frozenset()"
            if raw.count(needle) != 1:
                raise ValueError("Unexpected default ceiling")
            selected = b", ".join(json.dumps(s).encode() for s in ceiling)
            raw = raw.replace(needle, needle[:-1] + b"{" + selected + b"})")
        if sha256(raw).hexdigest() != digest:
            raise ValueError(f"Review changed candidate before staging: {name}")
        compile(raw, name, "exec")
        files[name] = raw
    return files


def stage(*, baseline=BASE, target=TARGET, ceiling=CEILING, prefix="astock-batch2-"):
    files = assemble(target=target, ceiling=ceiling)
    directory = Path(tempfile.mkdtemp(prefix=prefix))
    for name, raw in files.items():
        dest = directory / "payload" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as out:
            out.write(raw)
        if sha256(dest.read_bytes()).hexdigest() != target[name]:
            raise ValueError("Staging verification failed")
    manifest = {
        "local_candidate_only": True, "baseline": baseline,
        "require_absent": sorted(set(target) - set(baseline)), "replace": sorted(set(target) & set(baseline)),
        "payload": target, "maximum": ceiling, "initial_additions": [],
        "requires_separate_approval": True,
    }
    with (directory / "manifest.json").open("x", encoding="utf-8") as out:
        json.dump(manifest, out, indent=2, sort_keys=True)
        out.write("\n")
    return directory


if __name__ == "__main__":
    os.umask(0o077)
    print(stage())
