"""Personal web only. Offline fixtures, no external subscriptions, accounts or orders."""
from dataclasses import replace
import os
from pathlib import Path
import subprocess

import pandas as pd
import pytest
from jinja2 import Environment, FileSystemLoader

from app.strategy import desk_evidence as de, theme_focus_live as live
from app.strategy.desk_chan_quality import WatchMonitor, Observation
from tests.test_theme_focus import CODES, T, NOW, data, factor, frame

TEMPLATES = Path(__file__).resolve().parents[1]/"app/web/templates"
DAYS = ["20260608", "20260609", "20260610", "20260611", "20260612", "20260615"]
STOCK = CODES[0]
CHIP = dict(cost_15pct=8., cost_50pct=9., cost_85pct=11., cost_95pct=13., winner_rate=75.)
DAY = "20260615"


def test_peers_drop_the_security_from_both_endpoints_and_breadth():
    q = data([18]+[.2]*6)
    groups = {"重复": [*q, STOCK], "不足": CODES[:5]}
    f = {c: factor(c) for c in q}
    old = {c: .15 for c in q}
    old[STOCK] = -7.
    x = de.peers([STOCK], q, f, groups, {5: (310, old)})[STOCK]
    assert x["mapped"] == 2 and x["qualified"] == x["checked"] == 1 and not x["strong"]
    assert x["industry"]["n"] == 6 and x["industry"]["up"] == 6
    assert x["industry"]["windows"]["5"] == dict(n=6, seconds=310, change=.05, breadth=0.)
    assert x["best"]["rest"] == .2 and x["worst"] is None


def test_full_scan_and_overlap_not_just_the_leading_concept():
    q = data([0]+[1.2]*6+[-1]*6)
    groups = {"上行": CODES[:7], "回落": [STOCK]+CODES[7:13], "窄": CODES[:9]}
    f = {c: factor(c) for c in CODES[:7]}
    windows = {5: (300, dict.fromkeys(q, 0)), 15: (910, dict.fromkeys(q, .7))}
    x = de.peers([STOCK], q, f, groups, windows)[STOCK]
    assert x["checked"] == 3 and x["strong"] >= 1 and x["industry"]["strong"]
    assert x["best"]["name"] == "上行" and x["worst"]["name"] == "回落"
    assert x["industry"]["stage"] == "再走强"


@pytest.mark.parametrize("span,removed", [(299,0), (351,0), (320,2)])
def test_gaps_are_unknown_not_weak(span, removed):
    q = data([1.2]*10)
    x = de.peers([STOCK], q, {}, {"一": q}, {5:(span,dict.fromkeys(CODES[removed+1:10],0))})[STOCK]
    assert not x["checked"] and x["best"]["strong"] is None


def test_stale_quotes_and_missing_prior_do_not_contaminate_other_fields():
    q = data([1]*10)
    old = data([0]*10)
    old[CODES[2]]["ts"] -= 90
    q[CODES[1]]["ts"] -= 90
    f = {c:dict(factor(c),ma60=8.) for c in q}
    f[STOCK]["close"] = 12.
    view = dict(watch={STOCK:dict(code=STOCK)}, candidates=[dict(code=CODES[5])])
    de.enrich(view, q, f, {"示例":q}, {5:(300, live._Changes(old,T))},DAY,NOW,())
    x = view["watch"][STOCK]["evidence"]
    assert x["daily"] is None and x["pressure"] is None and x["day"] is None
    assert view["candidates"][0]["evidence"]["daily"]["supportive"]
    assert x["peers"]["industry"]["n"] == 8 and not x["peers"]["industry"]["windows"]


def test_pressure_quantiles_do_not_turn_into_a_price_peak():
    levels = dict(high20=11., high60=12., close=10.)
    x = de.pressure(10.5,10,levels,CHIP,11.)
    assert x["nearest"] == 11. and x["distance"] == 4.762
    assert set(x["sources"]) == {"high20","P85","resistance"}
    assert x["costs"]["nonwinner"] == 25.
    assert de.pressure(14,10,levels,CHIP)["nearest"] is None
    assert de.pressure(10,10,dict(levels,close=11.),dict(CHIP,cost_50pct=15))["markers"] == {}
    assert de.pressure(11,10,levels,dict(CHIP,winner_rate=float("nan")))["costs"] is None


def test_real_template_and_same_path_replacement_are_private(frame):
    root,_ = frame
    watch = [dict(ts_code=STOCK)]
    first = live.board_focus(watch)
    old = first["desk"]["watch"][STOCK]["evidence"]
    assert old["daily"]["supportive"] and old["peers"]["industry"]["n"] == 9
    assert old["periods"]["turn"] is old["periods"]["structure"] is None
    assert not old["pressure"]["costs"]
    folder = root/"tushare_cyq_perf_all"
    folder.mkdir()
    file = folder/(DAY+".parquet")
    for winner,day in ((75.,DAY),(80.,DAY),(80.,"20260612")):
        codes = [f"{600000+i}.SH" for i in range(4000)]
        pd.DataFrame(dict(CHIP,winner_rate=winner,trade_date=day,ts_code=codes)).to_parquet(file,index=False)
        os.utime(file,(T-3600,T-3600))
        costs = live.board_focus(watch)["desk"]["watch"][STOCK]["evidence"]["pressure"]["costs"]
        assert (costs["nonwinner"]==100-winner if day==DAY else costs is None)
    assert not old["pressure"]["costs"]
    assert "desk" not in live.research({})["focus"] and "desk" not in live.board_focus()
    template = Environment(loader=FileSystemLoader(TEMPLATES),autoescape=True).get_template("_realtime_content.html")
    assert "dkEvidence" in template.render(share_mode=False)
    assert "dkEvidence" not in template.render(share_mode=True)


def test_optional_failure_cannot_disable_original_board(frame, monkeypatch):
    def fail(*a, **kw):
        raise ValueError("bad optional input")
    monkeypatch.setattr(de,"enrich",fail)
    x=live.board_focus([dict(ts_code=STOCK)])
    assert x["market"] and x["desk"]["watch"][STOCK]["price"] > 0


def stream(minutes, *, adjustment="raw", source="fixture", slots=None):
    w=WatchMonitor(STOCK,DAYS,minutes,adjustment,source=source,basis_id="window")
    size=240//minutes
    stop=5*size+(slots or 60//minutes)
    end=w.source.state.ends[:stop]
    samples=[10.7,10.5,10.3,10.,10.2,10.5] if minutes==5 else [10.,10.5]
    for k,t in enumerate(end):
        j=k-len(end)
        c=samples[j] if j>=-len(samples) else 10.
        b=dict(symbol=STOCK,minutes=minutes,adjustment=adjustment,source_kind="standard_ohlcv",
               volume_kind="bar",basis_id="window",closed=True,source=source,end=t,
               open=c,high=c+.05,low=c-.05,close=c,volume=50 if j==-3 else 100)
        w.advance(b,now=t,warmup=True)
    return w


def test_closed_slots_and_same_time_volume_against_five_sessions():
    w,v=stream(30),stream(5)
    stamp=v.source.last_end
    assert stamp==w.source.last_end
    x=de.alignment(STOCK,10.5,stamp,{30:w,5:v})
    assert x["compatible"] and x["structure"]["direction"]==1
    assert x["turn"]["confirmed"] and x["turn"]["pivot_ratio"]==.5
    assert not de.alignment(STOCK,10.01,stamp,{5:v})["turn"]["confirmed"]
    assert not de.alignment(STOCK,10.5,stamp+301,{5:v})["turn"]
    assert not de.alignment(STOCK,10.5,stamp-1,{5:v})["turn"]
    assert not de.alignment("OTHER",10.5,stamp,{5:v})["turn"]
    assert not de.alignment(STOCK,10.5,stamp,{30:stream(30,adjustment="qfq")})["structure"]
    assert de.alignment(STOCK,10.5,stamp,{30:stream(30,source="other"),5:v})["compatible"] is False
    w.source.broken=True
    assert not de.alignment(STOCK,10.5,stamp,{30:w})["structure"]


def test_lunch_requires_new_local_path_and_no_am_carry():
    v=stream(5,slots=25)
    x=de.alignment(STOCK,10.5,v.source.last_end,{5:v,30:stream(30,slots=4)})
    assert x["structure"] is None and x["turn"]["confirmed"] is None


@pytest.mark.parametrize("label",["二买","三买"])
def test_watch_state_guard_equality_and_visible_clock(label):
    w=stream(30)
    t=w.source.last_end
    n=Observation(("fixture",),label,"形成中",1,t-3600,t-1800,t,10.,None,"offline")
    w.book.active[n.key]=n
    def signal(price):
        return de.alignment(STOCK,price,t,{30:w})["structure"]["signal"]
    assert signal(10.5)["state"]=="形成中"
    w.book.active[n.key]=replace(n,state="已锁定")
    assert not signal(10.)["intact"] and signal(10.5)["intact"]
    w.book.active[n.key]=replace(n,observed=t+1)
    assert signal(10.5) is None


def test_browser_classifies_only_complete_observations():
    code=(TEMPLATES/"_desk_evidence.html").read_text().split("<script>")[1].split("</script>")[0]
    cases=Path(__file__).with_name("desk_evidence_cases.js").read_text()
    subprocess.run(["node"],input="global.window={};"+code+cases,text=True,check=True,timeout=8)


def test_same_bar_opposing_observations_and_no_backdated_sector_evidence():
    from tests.test_desk_chan_quality import PATH
    days=pd.bdate_range("20260601",periods=16).strftime("%Y%m%d").tolist()
    w=WatchMonitor(STOCK,days,30,"raw",source="fixture",basis_id="window")
    for t,x in zip(w.source.state.ends,PATH):
        w.advance(dict(symbol=STOCK,minutes=30,adjustment="raw",source_kind="standard_ohlcv",
                       volume_kind="bar",basis_id="window",closed=True,source="fixture",end=t,
                       open=x,close=x,high=x+.05,low=x-.05,volume=100),now=t)
        if not any(o.label=="三买" and o.state=="已锁定" for o in w.last_changes):
            continue
        if not any(o.label=="二卖" for o in w.last_changes):
            continue
        def project(lag,tick):
            view=dict(watch={STOCK:dict(code=STOCK)},candidates=[])
            p=data([1]*8)
            for r in p.values():
                r.update(ts=t+tick,price=x)
            f={c:factor(c) for c in p}
            base=live._Changes(data([0]*8),T)
            now=de.datetime.fromtimestamp(t+lag,de.SHANGHAI)
            de.enrich(view,p,f,{"示例":p},{5:(305,base)},None,now,(),streams={STOCK:{30:w}})
            out=view["watch"][STOCK]["evidence"]
            assert out["peers"]["industry"]["strong"] and out["peers"]["strong"]==1
            return out["periods"]["structure"]
        s=project(1,0)
        assert s["signal"]["label"]=="三买" and s["counter"]["label"]=="二卖"
        assert s["signal"]["contemporaneous"] and not project(20,20)["signal"]["contemporaneous"]
        assert not project(0,-1)
        break
    else:
        pytest.fail("No opposing events in the fixture")


def test_unknown_themes_cannot_outrank_matched_ones_in_either_order():
    q=data([1]*20)
    groups={"缺匹配":CODES[:7],"可比":[STOCK]+CODES[7:13],"后缺":[STOCK]+CODES[13:20]}
    old=dict.fromkeys(CODES[7:13],0)
    for order in (groups,dict(reversed(groups.items()))):
        row=de.peers([STOCK],q,{},order,{5:(300,old)})[STOCK]
        assert row["qualified"]==3 and row["checked"]==1 and row["strong"]==1
        assert row["best"]["name"]=="可比" and not row["worst"]
