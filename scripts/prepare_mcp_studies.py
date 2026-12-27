"""Prepare a local-only, default-off delta on the reviewed V3 stock pool release."""
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

if __package__:
    from . import prepare_mcp_pool as prior
else:
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import prepare_mcp_pool as prior

ROOT, HANDLER, patch = prior.ROOT, prior.HANDLER, prior.patch
NEW = tuple("mcp_server/"+key+".py" for key in (
    "v3_research_contract","v3_research","v3_series","v3_history"))
TARGET = {
    "mcp_server/v2_readonly.py": "ee62dbfe320c1259a620cad7e8e18959ba762381ff0e00f45cd3dc41abf91d7d",
    "mcp_server/v3_research_contract.py": "e9d99925e70a1435ce597976513bd22b1820e7b86e9328161dd21486be3588ab",
    "mcp_server/v3_research.py": "9ddc8c1d5034cf9fd38988e2124e50edaefb9ef29a675325c4fc0ceca8141298",
    "mcp_server/v3_series.py": "bea5fcdc26152bf5900651d2763ce817358d375c435e98b3792037924d60e036",
    "mcp_server/v3_history.py": "ea97a6b668571486f928a42062604afcb0c7626268c66cdab27b72f3de360e39",
}


def candidate():
    raw = prior.assemble()[HANDLER]
    raw = patch(raw,"from mcp_server import context_contract, v3_pool,",
                "from mcp_server import v3_research, v3_research_contract as studies\nfrom mcp_server import context_contract, v3_pool,")
    raw = patch(raw,'    required=pool_wire.GRANTS if kind=="pool" else context_contract.request(kind,args)[0]',
                '''    required=(studies.required(args) if kind=="research" else
              pool_wire.GRANTS if kind=="pool" else context_contract.request(kind,args)[0])''')
    raw = patch(raw,'    if kind=="pool":','''    if kind=="research":
        data,generated=v3_research.read(cache,now,day,args)
    elif kind=="pool":''')
    raw = patch(raw,'POLICY.with_name("mcp-pool.json")))', '''POLICY.with_name("mcp-pool.json"))
                | batch_policy.read_scopes(studies.SCOPES,POLICY.with_name("mcp-studies.json")))''')
    raw = patch(raw,"    v3_pool.mount(router,read,run,permitted)",
                "    v3_pool.mount(router,read,run,permitted)\n    v3_research.mount(router,read,run,permitted)")
    files = {HANDLER:raw}
    for name in NEW:
        path = ROOT/name
        if path.resolve(strict=True)!=path:
            raise ValueError("Redirected source")
        files[name] = path.read_bytes()
    return files


# Only for integration tests. Deployment uses prepare_mcp_quality.
QUALITY = {
    "mcp_server/v3_history.py": "3450b2eccc98a1a12d1200b5f6bb9f04a96eca06cebae04d536946a01b8f97c1",
    "mcp_server/v3_research_contract.py": "eca4298605c4839f7fac343e5f4225076df936946aa6919eb923b69d402f7200",
}


def assemble():
    files = candidate()
    for name,data in files.items():
        compile(data,name,"exec")
    if {name:sha256(data).hexdigest() for name,data in files.items()}!={**TARGET,**QUALITY}:
        raise ValueError("Review V3 studies files before staging")
    return files


def stage():
    files = assemble()
    if QUALITY:
        raise ValueError("Retired package. Use prepare_mcp_quality.py")
    folder = Path(tempfile.mkdtemp(prefix="astock-studies-"))
    for name,raw in files.items():
        path = folder/"payload"/name
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open("xb") as f:
            f.write(raw)
        if sha256(path.read_bytes()).hexdigest()!=TARGET[name]:
            raise ValueError("Digest mismatch")
    baseline = {**prior.previous.v2.BASELINE, **prior.previous.TARGET, **prior.TARGET}
    baseline.update(prior.previous.DEPENDENCIES)
    for path in ("app/data/moneyflow.py", "app/data/kline_loader.py", "app/factors/core.py",
                 "app/strategy/key_levels.py", "app/strategy/trend_stage.py", "app/strategy/stock_profile.py",
                 "app/strategy/style_radar.py", "app/strategy/mainline.py", "app/strategy/concept_flow.py",
                 "app/strategy/sw_membership.py", "app/strategy/realtime_hub.py", "app/strategy/screener.py",
                 "app/web/templates/screener.html"):
        baseline[path] = sha256((ROOT/path).read_bytes()).hexdigest()
    manifest = dict(local_candidate_only=True, requires_separate_approval=True,
                    baseline=baseline, replace=[HANDLER], require_absent=NEW, payload=TARGET,
                    initial_additions=[], require_absent_policy="mcp-studies.json")
    (folder/"manifest.json").write_text(json.dumps(manifest,sort_keys=True,indent=2)+"\n")
    return folder


if __name__=="__main__":
    os.umask(0o077)
    print(stage())
