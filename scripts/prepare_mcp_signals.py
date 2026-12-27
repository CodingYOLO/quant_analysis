"""Stage a local default-off overlay. No SSH, activation or deployment."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile

if __package__:
    from . import prepare_mcp_studies as prior
else:
    import prepare_mcp_studies as prior

ROOT,HANDLER,patch = prior.ROOT,prior.HANDLER,prior.patch
HUB = "app/strategy/realtime_hub.py"
HUB_BASE = "7d8f0905e58ecb2a384d6cae2c28331277a5ea027fbfa0fc23dd797b0dcb2291"
NEW = ("mcp_server/v3_signal_contract.py","mcp_server/v33_diagnosis.py","mcp_server/v34_window.py")
TARGET = {
    "mcp_server/v2_readonly.py": "e28c4431eec92d686dda43d9b21e4f678ddebc175fb99fa4b5bb10568635f147",
    "app/strategy/realtime_hub.py": "a11eb4a896b159ac23d3d765b381455a024b6be5cec9f7d46c786be45cd61187",
    "mcp_server/v3_signal_contract.py": "d22a806e04439b6637ba03b14e6f7ffdb4ae8d6ea196daa1144f6515f65db044",
    "mcp_server/v33_diagnosis.py": "cef096ff492730a6c9e0c4f3a335bf51e429753115ac911a49f09c89ef13b815",
    "mcp_server/v34_window.py": "6675e6b6411c164df1c677d41a5ee5856f5c7c4ab8131f2ce7caf3baf593c1e5"
}
DEPENDENCIES = (
    "app/strategy/stock_pool.py","app/strategy/bull_hunter.py","app/strategy/ambush_board.py",
    "app/strategy/ambush_live.py","app/strategy/resonance.py","app/strategy/divergence_radar.py",
    "app/strategy/surge_radar.py","app/strategy/key_levels.py","app/strategy/realtime_fund.py",
    "app/strategy/realtime_scan.py","app/strategy/screener.py","app/factors/wyckoff.py",
    "app/strategy/sector_attribution.py","app/strategy/chip_cost.py","app/backtest/strategy_scout.py",
    "app/web/templates/screener.html","app/data/fullpush/parser.py","app/factors/core.py")


def source(name):
    path=ROOT/name
    if path.resolve(strict=True)!=path:
        raise ValueError("Redirected source")
    return path.read_bytes()


def candidate():
    raw=prior.assemble()[HANDLER]
    raw=patch(raw,"from mcp_server import v3_research,",
              "from mcp_server import v3_signal_contract as signals, v33_diagnosis, v34_window\nfrom mcp_server import v3_research,")
    raw=patch(raw,'    required=(studies.required(args) if kind=="research" else',
              '''    required=(signals.required(args) if kind=="signals" else
              studies.required(args) if kind=="research" else''')
    raw=patch(raw,'    if kind=="research":','''    if kind=="signals":
        live=args["kind"]=="intraday"
        _require(not live or opened)
        reader=v34_window if live else v33_diagnosis
        data,generated=reader.read(cache,now,day,args)
    elif kind=="research":''')
    raw=patch(raw,'live=False,today_open=opened,','live=(kind=="signals" and live),today_open=opened,')
    raw=patch(raw,'POLICY.with_name("mcp-studies.json")))', '''POLICY.with_name("mcp-studies.json"))
                | batch_policy.read_scopes(signals.SCOPES,POLICY.with_name("mcp-signals.json")))''')
    raw=patch(raw,"    v3_research.mount(router,read,run,permitted)",
              """    v3_research.mount(router,read,run,permitted)
    v33_diagnosis.mount(router,read,run,permitted)
    v34_window.install(permitted)""")
    hub=source(HUB)
    if sha256(hub).hexdigest()!=HUB_BASE:
        raise ValueError("Website sampler has changed")
    anchor="    _BREADTH_HISTORY.append((now, breadth))"
    hub=patch(hub,anchor,anchor+'''
    try:
        from mcp_server.v34_window import capture
        capture()
    except Exception:
        logger.warning("Optional MCP window unavailable")''')
    return {HANDLER:raw,HUB:hub,**{name:source(name) for name in NEW}}


# Only for integration tests. Deployment uses prepare_mcp_quality.
QUALITY = {
    "mcp_server/v3_signal_contract.py": "f055c2b0c50512e05027cb7c26bbc96e44981da51bb469a5cb3d9f3ad0abdea3",
    "mcp_server/v33_diagnosis.py": "7fa92dbcdbf997be11baf78ab15994ada9e58d7ad425110eafb92e3e31db0745",
    "mcp_server/v34_window.py": "b401b9a04ebc1c39210e34be62f0eb5eb77faa36bb7b2492b153f2327a2727fd",
}


def assemble():
    files=candidate()
    for name,data in files.items():
        compile(data,name,"exec")
    if {name:sha256(data).hexdigest() for name,data in files.items()}!={**TARGET,**QUALITY}:
        raise ValueError("Review signal files before staging")
    return files


def stage():
    files=assemble()
    if QUALITY:
        raise ValueError("Retired package. Use prepare_mcp_quality.py")
    baseline={**prior.prior.previous.v2.BASELINE, **prior.prior.previous.TARGET,
              **prior.prior.TARGET, **prior.TARGET, HUB:HUB_BASE}
    for name in DEPENDENCIES:
        baseline[name]=sha256(source(name)).hexdigest()
    folder=Path(tempfile.mkdtemp(prefix="astock-signals-"))
    for name,data in files.items():
        path=folder/"payload"/name
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open("xb") as f:
            f.write(data)
        if sha256(path.read_bytes()).hexdigest()!=TARGET[name]:
            raise ValueError("Stage changed")
    manifest=dict(local_candidate_only=True,requires_separate_approval=True,baseline=baseline,
                  replace=[HANDLER,HUB],require_absent=NEW,payload=TARGET,
                  initial_additions=[],require_absent_policy="mcp-signals.json")
    (folder/"manifest.json").write_text(json.dumps(manifest,sort_keys=True,indent=2)+"\n")
    return folder


if __name__=="__main__":
    print(stage())
