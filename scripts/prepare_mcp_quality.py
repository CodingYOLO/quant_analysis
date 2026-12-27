"""Build a local-only five-file delta or print the bounded read-only QA program."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

if __package__:
    from . import prepare_mcp_signals as signals
else:
    import prepare_mcp_signals as signals

STUDIES = signals.prior
TARGET = {**STUDIES.QUALITY, **signals.QUALITY}
LIVE = {**STUDIES.TARGET, **signals.TARGET}
CHECK = "scripts/check_mcp_l1_units.py"
CHECK_HASH = "8767fd3b2888915f1277ef48f978ff90b5c6ec56279c3c2e4d4711296595bc8d"
CONTINUITY_HASH = "6a3d71104ae1f36723c308e70a3eda2b0eb402554ca067f38be03adc7f299b5e"


def verified(name, digest):
    source = signals.source(name)
    if sha256(source).hexdigest()!=digest:
        raise ValueError("Unreviewed input: "+name)
    compile(source,name,"exec")
    return source


def assemble():
    if len(TARGET)!=5 or not TARGET.keys()<=LIVE.keys():
        raise ValueError("Not the five reviewed replacements")
    return {k:verified(k,v) for k,v in TARGET.items()}


def stage():
    files=assemble()
    folder=Path(tempfile.mkdtemp(prefix="astock-quality-"))
    for name,raw in files.items():
        path=folder/"payload"/name
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open("xb") as out:
            out.write(raw)
        if sha256(path.read_bytes()).hexdigest()!=TARGET[name]:
            raise ValueError("Staging mismatch")
    record=dict(local_candidate_only=True,requires_separate_approval=True,
                baseline={name:LIVE[name] for name in files},replace=sorted(files),
                payload=TARGET,unchanged={name:LIVE[name] for name in LIVE.keys()-files.keys()},
                keep_disabled=["v34_intraday","v34_etf_basket"],initial_additions=[])
    (folder/"manifest.json").write_text(json.dumps(record,sort_keys=True,indent=2)+"\n")
    return folder


def probe_source():
    # stdout is Python source only. The remote interpreter runs with -B.
    # This path does not import the app or run any HTTP requests on the Mac.
    name="mcp_server/v34_window.py"
    source=verified(name,TARGET[name]).decode()
    audit=verified(CHECK,CHECK_HASH).decode()
    prefix="""import sys,types,mcp_server
q=types.ModuleType('mcp_server.v34_window')
sys.modules[q.__name__]=q
mcp_server.v34_window=q
"""
    return prefix + "exec(compile("+repr(source)+",'<unit-qa>','exec'),q.__dict__)\n"+audit


def continuity_source(slot, match):
    """Emit a *separate* bounded diagnostic, only after explicit operator checks."""
    if slot not in ("am", "pm") or match not in {
        f"volume_x{v}_counter_x{c}" for v in (1,100) for c in (1,100)
    }:
        raise ValueError("Require a slot and one exact paired result")
    code = verified("scripts/check_mcp_continuity.py",CONTINUITY_HASH).decode()
    # The single-read module is imported, never executed as a second 09:40 probe.
    return f"""import types,json
audit=types.ModuleType('fixed_sample')
exec(compile({probe_source()!r},'<paired-reader>','exec'),audit.__dict__)
from mcp_server.factor_screen_preview import cached_session
{code}
print(json.dumps(run(audit,{slot!r},{match!r},cached_session,
                     lambda:datetime.now(audit.TZ),audit.one_get),sort_keys=True))
"""


if __name__=="__main__":
    if sys.argv[1:]==["--probe-source"]:
        print(probe_source())
    elif len(sys.argv)==4 and sys.argv[1]=="--continuity-source":
        print(continuity_source(sys.argv[2],sys.argv[3]))
    elif not sys.argv[1:]:
        print(stage())
    else:
        raise SystemExit("Use no options to stage, --probe-source, or --continuity-source SLOT MATCH.")
