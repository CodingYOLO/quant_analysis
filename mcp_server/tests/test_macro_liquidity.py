"""Offline contract checks. No credential, network, UI or user-state dependency."""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import sqlite3
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from mcp_server import macro_liquidity as mod
from mcp_server.tunnel import financial_tools as tools

NOW = datetime(2026,12,29,21,tzinfo=mod.SHANGHAI)
STAMP = "2026-12-29 19:53:52"


def packet():
    return dict(checked=NOW.isoformat(), trading=True, target="20261229", day="20261229",
                prior="20261228", items={
                    "margin_balance":["20261228",STAMP,100.,1,2,None],
                    "turnover_total":["20261229",STAMP,24.,-1,-3,2],
                    "adv_dec_ratio":["20261229",STAMP,0.,0,0,0],
                    "untrusted":["do not echo"]},
                vs=[5,None],pairs={"007":[0,STAMP]},explain_cached="do not echo")


@pytest.mark.parametrize("recipient",["codex","real"])
def test_two_channels_and_revocation(monkeypatch,recipient):
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            return NOW.astimezone(tz)
    monkeypatch.setattr(tools,"datetime",Clock)
    active=set()
    monkeypatch.setattr(tools,"codex_permissions" if recipient=="codex" else "permissions",
                        lambda:frozenset(active))
    reads=[]
    @contextmanager
    def authorized(tool,purpose,allowed):
        assert tool==mod.TOOL and purpose=="macro" and allowed()
        yield
    guard=SimpleNamespace(recipient=recipient,authorized=authorized,recheck=lambda:None)
    def build():
        return tools.build(guard,codex_access=object() if recipient=="codex" else None)
    def listed(server):
        return {x.name:x for x in asyncio.run(server.list_tools())}
    old=build()
    active.add(mod.GRANT)
    assert mod.TOOL not in listed(old)
    new=build()
    assert listed(new)[mod.TOOL].annotations.read_only_hint
    monkeypatch.setattr(mod,"collect",lambda:reads.append(1) or packet())
    with pytest.raises(ToolError):
        asyncio.run(new.call_tool(mod.TOOL,{"date":"20200101"}))
    assert not reads
    assert "turnover_total" in str(asyncio.run(new.call_tool(mod.TOOL,{})))
    assert reads==[1]
    def revoke():
        active.clear()
        return packet()
    monkeypatch.setattr(mod,"collect",revoke)
    with pytest.raises((ToolError,PermissionError)):
        asyncio.run(new.call_tool(mod.TOOL,{}))
    assert mod.TOOL not in listed(new)
    active.add(mod.GRANT)
    guard.recipient=None
    assert mod.TOOL not in listed(build())


def test_projection_and_date_boundary():
    p=packet()
    result=mod.project(p,NOW)
    assert result["available"] and result["coverage"]["paired"]==1
    assert "do not echo" not in json.dumps(result)
    assert result["metrics"]["adv_dec_ratio"]["value"]==0
    assert result["metrics"]["margin_balance"]["as_of"]=="2026-12-28"
    assert result["spreads"]["007"]["bp"]==0
    p["day"]="20261228"
    result=mod.project(p,NOW)
    assert not result["available"] and "metrics" not in result
    with pytest.raises(ValueError):
        mod.project(packet(),NOW+timedelta(seconds=35))
    with pytest.raises(ValueError):
        mod.project(packet(),NOW+timedelta(days=1))


@pytest.mark.parametrize("bad",["asof","nan","bool","future","text"])
def test_drop_one_invalid_metric(bad):
    p=packet()
    row=p["items"]["margin_balance"]
    if bad=="asof":
        row[0]="20261229"
    elif bad=="future":
        row[1]="2026-12-30 00:00:00"
    else:
        row[2]={"nan":float("nan"),"bool":True,"text":"nan"}[bad]
    result=mod.project(p,NOW)
    assert "margin_balance" in result["missing"] and "turnover_total" in result["metrics"]


@pytest.mark.parametrize("broken",[None,"run","source","stale","amount","lag"])
def test_site_requires_same_run_and_recomputed_fixing(broken):
    db=sqlite3.connect(":memory:")
    db.row_factory=sqlite3.Row
    db.executescript("""CREATE TABLE metric_meta(code,enabled);
    CREATE TABLE macro_daily(code,trade_date,value,source,as_of,is_stale,source_run_id,ingested_at);""")
    for code,value in (("fr007",2.25),("fdr007",2.0)):
        db.execute("INSERT INTO metric_meta VALUES (?,1)",(code,))
        a=code=="fr007"
        db.execute("INSERT INTO macro_daily VALUES (?,?,?,?,?,?,?,?)",(
            code,"20261229",value,"other" if a and broken=="source" else "akshare:repo_rate_hist",
            "20261228" if a and broken=="lag" else "20261229",int(a and broken=="stale"),
            "other" if a and broken=="run" else "ok",STAMP))
    def calc(con,day,enabled):
        return dict(ok=True,date=day,days=[day],metrics={k:dict(value=2,delta={}) for k in mod.FIELDS},
                    terms=[dict(term="007",value=24 if broken=="amount" else 25)])
    data=mod._snapshot(db,"20261229",calc)
    assert bool(data["pairs"])==(broken is None)
    db.close()


def test_remote_operation_boundaries():
    src=mod.program().decode()
    compile(src,"<macro>","exec")
    assert "mode=ro&immutable=1" in src and "query_only=ON" in src
    assert "version()!=before" in src and "cached_session" in src and "read_liquidity" in src
    for denied in ("build_panel","init_db","executescript","requests.","os.environ","explain_cached"):
        assert denied not in src
