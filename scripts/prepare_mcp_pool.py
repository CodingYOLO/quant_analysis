"""Assemble only the private stock-pool delta on top of the verified V2 eight-file release."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile

if __package__:
    from . import prepare_mcp_context as previous
else:
    import prepare_mcp_context as previous

ROOT = previous.v2.ROOT
HANDLER, SCREEN = previous.HANDLER, previous.SCREEN
NEW = ("mcp_server/v3_pool_contract.py", "mcp_server/v3_pool.py")
patch = previous.v2.patch
TARGET = {
    "mcp_server/v2_readonly.py": "84477eb947aeeb8c8fda843f4872a378d4b8823a87d358ebf3fd35184cc70656",
    "mcp_server/v2_screen.py": "09fcd3e5baf5f8fb02a6d59f0007a3cb29a2c79189be2bba9300886dea71a9f1",
    "mcp_server/v3_pool_contract.py": "fa2b19f6698a412c86d294c80115f8ad4069117f919360023cb0ee1a603e8fb5",
    "mcp_server/v3_pool.py": "a761de40dbac636af92d6517b116c48166d9dcdb51e45131d220bef898a90b7c"
}


def candidate():
    files = previous.assemble()
    raw = patch(files[SCREEN], "def read(cache, now, day, options):", "def read(cache, now, day, options, *, plan=None):")
    raw = patch(raw, "    keys, order = validate(**options)",
                "    keys, order = validate(**options) if plan is None else (plan.keys, plan.order)")
    raw = patch(raw, "    extra = sorted(cols-set(data))",
                "    if plan is not None:\n        cols |= plan.columns\n    extra = sorted(cols-set(data))")
    raw = patch(raw, "    result = filter_frame(data,**options)",
                "    result = filter_frame(data,**options) if plan is None else plan.evaluate(data, signatures, day)")
    screen = raw
    raw = patch(files[HANDLER], "from mcp_server import context_contract",
                "from mcp_server import context_contract, v3_pool, v3_pool_contract as pool_wire")
    raw = patch(raw, "\n    required,_=context_contract.request(kind,args)",
                '\n    required=pool_wire.GRANTS if kind=="pool" else context_contract.request(kind,args)[0]')
    raw = patch(raw, '    if kind=="context":', '''    if kind=="pool":
        from mcp_server import v2_screen
        plan=v3_pool.Plan(args,v2_screen)
        data=v2_screen.read(cache,now,day,plan.options,plan=plan)
        generated=data.pop("generated_at")
    elif kind=="context":''')
    raw = patch(raw, "return active() | batch_policy.read_scopes(context_contract.SCOPES,POLICY)",
                '''return (active() | batch_policy.read_scopes(context_contract.SCOPES,POLICY)
                | batch_policy.read_scopes({"v3_pool"},POLICY.with_name("mcp-pool.json")))''')
    raw = patch(raw, '    @router.get("/v2/{kind}")',
                '    v3_pool.mount(router,read,run,permitted)\n\n    @router.get("/v2/{kind}")')
    payload = {HANDLER:raw, SCREEN:screen}
    for name in NEW:
        path = ROOT/name
        if path.resolve(strict=True)!=path:
            raise ValueError("Redirected source")
        payload[name] = path.read_bytes()
    return payload


def assemble():
    payload = candidate()
    for name, raw in payload.items():
        compile(raw,name,"exec")
    if {k:sha256(v).hexdigest() for k,v in payload.items()} != TARGET:
        raise ValueError("Review stock-pool payload before staging")
    return payload


def stage():
    payload = assemble()
    folder = Path(tempfile.mkdtemp(prefix="astock-pool-"))
    for name,raw in payload.items():
        dest = folder/"payload"/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(raw)
        if sha256(dest.read_bytes()).hexdigest()!=TARGET[name]:
            raise ValueError("Staged verification failed")
    manifest = dict(local_candidate_only=True, requires_separate_approval=True,
                    baseline=previous.TARGET, replace=[SCREEN,HANDLER], require_absent=NEW,
                    initial_additions=[], payload=TARGET)
    (folder/"manifest.json").write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n")
    return folder


if __name__ == "__main__":
    print(stage())
