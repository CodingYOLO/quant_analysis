"""Offline timing, receipt, privacy and one-shot guards. No SSH or market access."""
from datetime import timedelta
import json
import os
from types import SimpleNamespace

import pytest

from scripts import run_v34_20261231 as q

MATCH = "volume_x1_counter_x100"


def paired():
    return dict(paired=1, matched=1, units={k:int(k == MATCH) for k in q.UNITS})


def body(slot):
    if slot == "spot":
        return dict(paired(), observed=1, priced=1, assumption="amount_yuan", enables_access=False)
    first = q.window(slot)[0]
    steps = q.SLOTS[slot][2]-1
    return dict(slot=slot, frames=steps+1, checked_steps=steps, active_steps=steps,
                windows=[5,15,30] if slot=="am" else [5], approved_for_analysis=False,
                first_check=first.isoformat(), last_check=(first+timedelta(seconds=steps*30)).isoformat())


def exercise(tmp_path,slot,*,advance=2400,oversleep=0,fail=False):
    (tmp_path/"reports").mkdir(exist_ok=True)
    start = q.window(slot)[0]
    args = SimpleNamespace(now=start-timedelta(seconds=advance), calls=[])
    def sleep(seconds):
        args.now += timedelta(seconds=seconds+oversleep)
    def invoke(name,match,clock):
        args.calls.append((name,match,clock()))
        if fail:
            raise OSError("PRIVATE_DIAGNOSTIC")
        return q.receipt(name,body(name))
    result = q.execute(tmp_path,slot,lambda:args.now,sleep,invoke)
    if args.calls:
        stamp = args.now.timestamp()
        os.utime(tmp_path/"reports/v34_20261231"/(slot+".json"),(stamp,stamp))
    return result,args.calls


def test_one_shot_local_wait_and_followups(tmp_path):
    for slot in ("spot","am","pm"):
        result,calls=exercise(tmp_path,slot)
        assert calls == [(slot,None if slot=="spot" else MATCH,q.window(slot)[0])]
        if slot!="spot":
            assert result["windows"]==body(slot)["windows"]
            assert set(result)=={"frames","checked_steps","active_steps","windows"}
        assert not exercise(tmp_path,slot)[1]
    names={p.name for p in (tmp_path/"reports/v34_20261231").iterdir()}
    assert names=={"spot.json","am.json","pm.json"}


@pytest.mark.parametrize("slot",list(q.SLOTS))
@pytest.mark.parametrize("kwargs",[dict(advance=86400),dict(oversleep=3900),
                                   dict(advance=-300),dict(advance=-86400)])
def test_no_early_or_late_network(tmp_path,slot,kwargs):
    assert not exercise(tmp_path,slot,**kwargs)[1]


@pytest.mark.parametrize("problem",["missing","symlink","duplicate","zero","ambiguous",
                                     "wrong_day","marker","bool","unexpected_key","failed_am"])
def test_refuse_bad_prerequisite(tmp_path,problem):
    d=tmp_path/"reports/v34_20261231"
    d.mkdir(parents=True,mode=0o700)
    r=paired()
    p=d/"spot.json"
    if problem=="zero":
        r["matched"]=0
    if problem=="ambiguous":
        r["units"]["volume_x100_counter_x100"]=1
    if problem=="bool":
        r["paired"]=True
    if problem=="unexpected_key":
        r["text"]="PRIVATE_DIAGNOSTIC"
    if problem=="duplicate":
        (d/"spot2.json").write_text("invalid")
    if problem=="marker":
        (d/"spot.attempt").touch()
    if problem=="failed_am":
        (d/"am.json").write_text('{"stopped":"source_tick_or_scale"}')
        (d/"am.json").chmod(0o600)
        t=q.window("am")[0].timestamp()
        os.utime(d/"am.json",(t,t))
    if problem=="symlink":
        p.symlink_to(tmp_path/"nonexistent")
    elif problem!="missing":
        p.write_text(json.dumps(r))
        p.chmod(0o600)
        t=q.window("spot")[0].timestamp()-(86400 if problem=="wrong_day" else 0)
        os.utime(p,(t,t))
    r,calls=exercise(tmp_path,"pm" if problem=="failed_am" else "am")
    assert not calls and r=={"skipped":"missing_or_conflicting_evidence"}


def test_no_retry_no_raw_output(tmp_path):
    answer,calls=exercise(tmp_path,"spot",fail=True)
    assert len(calls)==1 and answer["skipped"]=="check_failed_no_retry"
    assert not exercise(tmp_path,"spot")[1]
    assert not exercise(tmp_path,"am")[1]
    assert "PRIVATE_DIAGNOSTIC" not in (tmp_path/"reports/v34_20261231/spot.json").read_text()
    with pytest.raises(ValueError):
        q.decode(b'{"matched":0,"matched":1}')
    unknown=body("spot")
    unknown["units"][MATCH]=unknown["matched"]=0
    assert q.receipt("spot",unknown)["skipped"]=="units_unresolved"
    assert q.receipt("spot",dict(skipped="PRIVATE_DIAGNOSTIC"))=={"skipped":"probe_failed"}


def test_unfinished_marker_excludes_other_worker(tmp_path):
    d=tmp_path/"reports/v34_20261231"
    d.mkdir(parents=True,mode=0o700)
    (d/"spot.attempt").touch()
    assert not exercise(tmp_path,"spot")[1]
    assert not (d/"spot.json").exists()


def test_exact_programs_and_transport_guards(monkeypatch):
    for slot in q.SLOTS:
        for key in ([None] if slot=="spot" else q.UNITS):
            src=q.program(slot,key)
            assert src.count(b'APPROVED_DAY = "2026-12-31"')==1 and b'2026-12-30' not in src
    with pytest.raises(ValueError):
        q.program("am","bad")
    seen=[]
    monkeypatch.setattr(q,"target",lambda:"redacted")
    def fake(args,**kw):
        seen.append(args)
        return SimpleNamespace(returncode=0,stdout=json.dumps(body("spot")).encode())
    monkeypatch.setattr(q.subprocess,"run",fake)
    start,end=q.window("spot")
    with pytest.raises(ValueError):
        q.request("spot",None,lambda:start-timedelta(seconds=1))
    clocks=iter([start,end])
    with pytest.raises(ValueError):
        q.request("spot",None,lambda:next(clocks))
    assert not seen
    assert q.request("spot",None,lambda:start)==paired()
    assert len(seen)==1 and "StrictHostKeyChecking=yes" in seen[0]
    monkeypatch.setattr(q,"BUILD_SHA","broken")
    with pytest.raises(ValueError):
        q.program("spot",None)


@pytest.mark.parametrize("slot", list(q.SLOTS))
def test_streamed_program_refuses_unconfirmed_day(monkeypatch, capsys, slot):
    """Run the exact program locally with no possible quote transport."""
    import datetime
    import http.client
    import sys
    import mcp_server
    from mcp_server import factor_screen_preview, v34_window

    start = q.window(slot)[0]

    class Clock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return start.astimezone(tz)

    calls = []
    def no_calendar(*args):
        calls.append("calendar")
        return False, None

    monkeypatch.setattr(mcp_server, "v34_window", v34_window)
    monkeypatch.setitem(sys.modules, "mcp_server.v34_window", v34_window)
    monkeypatch.setattr(factor_screen_preview, "cached_session", no_calendar)
    monkeypatch.setattr(http.client, "HTTPConnection", lambda *a, **kw: pytest.fail("HTTP"))
    monkeypatch.setattr(datetime, "datetime", Clock)
    exec(q.program(slot, None if slot == "spot" else MATCH), {"__name__": "__main__"})
    result = q.receipt(slot, q.decode(capsys.readouterr().out.encode()))
    assert calls == ["calendar"]
    if slot == "spot":
        assert result == {"skipped": "outside_approved_window"}
    else:
        assert result["frames"] == 0 and result["stopped"] == "outside_window_or_calendar"
