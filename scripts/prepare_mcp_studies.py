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
    "mcp_server/v3_research_contract.py": "8100e022bfda320befc41d5a21e13c0875ab294dd7ce2ebc53a1a42e18c6dceb",
    "mcp_server/v3_research.py": "f0b8254d2e596334ef382fd5b80dc798d5b0adb49107972da25eb1a2e924ef41",
    "mcp_server/v3_series.py": "bea5fcdc26152bf5900651d2763ce817358d375c435e98b3792037924d60e036",
    "mcp_server/v3_history.py": "2667cb7612ebc831da4a8e6ec88429e80d0b4fd9c8ec697baea353ec7ecb8f00",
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


def assemble():
    files = candidate()
    for name,data in files.items():
        compile(data,name,"exec")
    if {name:sha256(data).hexdigest() for name,data in files.items()}!=TARGET:
        raise ValueError("Review V3 studies files before staging")
    return files


def stage():
    files = assemble()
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
