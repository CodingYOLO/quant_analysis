"""No acquisition, delivery, inference, production imports or private account access."""
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from types import SimpleNamespace

import pandas as pd
import pytest

from app.nodes import sector_brief as b
from app.notify.report_mail import render_alternatives
from app.web.report_reader import render_report

DAY = "20261231"
DAYS = ["20261225", "20261228", "20261229", "20261230", DAY]
NOW = datetime(2026, 12, 31, 18, 35, tzinfo=b.SHANGHAI)
ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("nets", "expected"), [
    ([-3,-1], "流出收窄，仍为负"), ([-1,3], "由负转正"), ([2,-1], "由正转负"),
    ([2,1], "净流入减弱"), ([-2,0], "净额为零"), ([0,3], "净流入"), ([-2,-3], "净流出扩大"),
])
def test_change(nets, expected):
    assert b._change(nets) == expected


def test_fixed_members_no_fake_history_or_silent_zero():
    codes = set(range(10))
    r = dict(money_flow_1d=10, sample_count=10)
    px = dict.fromkeys(codes,1)
    five = [dict.fromkeys(codes,1) for _ in range(5)]
    del five[0][2]
    x = b._measure(r,codes,px,five)
    assert x["n"] == 9 and x["nets"] == [9]*5
    del five[1][0]
    assert b._measure(r,codes,px,five)["nets"] == [10,10,10]
    assert b._measure(r,codes,px,[{},five[-1]])["nets"] == [10]
    assert not b._measure(dict(r,money_flow_1d=1000),codes,px,five)
    assert not b._measure(dict(r,money_flow_1d=float("nan")),codes,px,five)
    assert not b._measure(dict(r,money_flow_1d=0),codes,px,[{}])
    assert b._condition(dict(nets=[-3,-1,-1,1,1],mid=1,n=5,up=3))[0]=="单日修复"


def database(root):
    p = root/"theme_heat.db"
    db = sqlite3.connect(p)
    db.executescript("""
        CREATE TABLE theme_heat_all_in_one(trade_date,theme_type,theme_name,created_at,
                       heat_score,money_flow_1d,sample_count,breadth_ma20);
        CREATE TABLE theme_llm(trade_date,theme_type,theme_name,created_at,
                       score_llm,news_evidence,web_sources);
    """)
    for typ,n,score,amt in [("industry","甲",88,5),("industry","乙",88,-5),
                             ("concept","甲",76,5),("concept","丙",97,999)]:
        db.execute("INSERT INTO theme_heat_all_in_one VALUES (?,?,?,?,?,?,?,?)",
                   (DAY,typ,n,"2026-12-31 18:00:12",score,amt,5,63))
        db.execute("INSERT INTO theme_heat_all_in_one VALUES (?,?,?,?,?,?,?,?)",
                   (DAYS[-2],typ,n,"2026-12-30 18:00:12",score-6,amt,5,63))
    db.execute("INSERT INTO theme_llm VALUES (?,?,?,?,?,?,?)",
               (DAY,"industry","甲","2026-12-31 18:10:03",78,'["甲的示例公告"]',
                '[{"site":"示例报","date":"2026-12-31","title":"甲的示例公告"}]'))
    for d,stamp in [(DAYS[-2],"2026-12-30 18:00:00"),(DAY,"2026-12-31 19:00:00")]:
        db.execute("INSERT INTO theme_llm VALUES (?,?,?,?,?,?,?)",(d,"concept","甲",stamp,99,"[]","[]"))
    db.commit()
    db.close()
    created=NOW.replace(minute=30).timestamp()
    os.utime(p,(created,created))
    return p


@pytest.mark.parametrize(("title","date","match"),[
    ("真实标题示例","2026-12-31",True),("真实标题示例","2026-12-30",False),
    ("<img src=x>","2026-12-31",False),("[a](https://bad)","2026-12-31",False),
    ("事件\n### 插入","2026-12-31",False),
])
def test_news_requires_exact_date_title_and_safe_text(title,date,match):
    row=dict(heads=json.dumps([title]),sources=json.dumps([dict(site="示例",title=title,date=date)]))
    assert bool(b._headline(row,"2026-12-31")) is match
    assert not b._headline(dict(row,heads='["另一篇"]'),"2026-12-31")
    assert not b._headline(dict(row,heads='broken'),"2026-12-31")


@pytest.fixture
def dates(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.replace(hour=21).astimezone(tz)
    monkeypatch.setattr(b, "datetime", Clock)
    monkeypatch.setattr(b,"cached_session",lambda *a:(True,DAY))
    # Real calendar reads register a file checked at the end of the snapshot.
    token = b._version(Path(__file__), 2 << 20)
    monkeypatch.setattr(b.v3_series,"calendar",lambda *a:(DAYS,{Path(__file__):token}))


def test_data_gate_and_mail(tmp_path,monkeypatch,dates):
    path=database(tmp_path)
    stamp=b._stamp(path)
    monkeypatch.setattr(b,"fixed_table",lambda *_:pd.DataFrame({"ts_code":range(4000),"pct_chg":[1]*4000}))
    monkeypatch.setattr(b,"money",lambda *_:pd.Series([1]*5+[-1]*5))
    monkeypatch.setattr(b,"_samples",lambda *_:{("industry","甲"):set(range(5)),
        ("industry","乙"):set(range(5,10)),("concept","甲"):set(range(5)),("concept","丙"):set(range(5))})
    result=b.section(tmp_path,DAY,now=NOW)
    assert "行业 · 甲" in result and "概念 · 甲" in result and "概念 · 丙" not in result
    assert result.count("第 1 名")==2 and result.count("AI 研判 78")==1
    assert "上涨却净流出" in result and "AI 未评分" in result and "99 分" not in result
    assert "甲的示例公告" in result and "+6.0 分" in result and "五日合计" in result
    assert "三日合计 +15.00 亿" in result and "行业共 2 个可比" in result
    plain, html=render_alternatives(result)
    for text in (plain,html,render_report(result)):
        assert "五日合计" in text and "板块复盘" in text and "###" not in text
    assert b._stamp(path)==stamp and list(tmp_path.iterdir())==[path]
    assert not b.section(tmp_path,DAYS[-2],now=NOW)
    assert not b.section(tmp_path,DAY,now=NOW.replace(hour=14))
    path.with_name(path.name+"-wal").write_bytes(b"pending")
    assert not b.section(tmp_path,DAY,now=NOW)


def test_pending_version_no_stale_fallback(tmp_path,dates,monkeypatch):
    assert not b.section(tmp_path,DAY,now=NOW) and not list(tmp_path.iterdir())
    database(tmp_path)
    tokens=iter([1,2])
    monkeypatch.setattr(b,"_stamp",lambda _:next(tokens))
    with pytest.raises(ValueError):
        b._themes(tmp_path, DAY, DAYS[-2], NOW)
    monkeypatch.setattr(b,"cached_session",lambda *a:(False,DAYS[-2]))
    assert not b.section(tmp_path,DAY,now=NOW)


def test_diagnosis_independent_kind_window_and_candidate(tmp_path,monkeypatch,dates):
    sector=dict(sector="甲",state="健康上行",net_today=2,net5=6,n=15,ma5=72)
    flow=dict(sector="甲",kind="行业",f1d=2,net5=6,n=15,net_seq=[1,1,1,1,2])
    data=dict(date=DAY,n_total=1,sectors=[sector],flow_map={"dates":DAYS},
              flow_rows=[dict(flow,kind="概念",net5=-1),flow])
    monkeypatch.setattr(b,"diagnosis",lambda *_:data)
    run=lambda:b.section(tmp_path,DAY,candidates=["甲"],now=NOW.replace(hour=20))
    assert "与候选行业同名" in run() and "健康上行" in run() and "较上日净流入扩大" in run()
    assert "与候选行业同名" not in b.section(tmp_path,DAY,candidates=[],now=NOW)
    for key,value in [("date",DAYS[-2]),("flow_map",{"dates":DAYS[1:]}),
                      ("flow_rows",[dict(flow,net_seq=[None,1,1,1,2])]),
                      ("flow_rows",[dict(flow,net_seq=[1,1,1,1,20])])]:
        with monkeypatch.context() as context:
            context.setitem(data,key,value)
            assert not run()


def test_diagnosis_after_warmup_cannot_backfill_old_report(tmp_path, dates):
    path = tmp_path / "sector_diagnosis" / (DAY + "_L2_v10.json")
    path.parent.mkdir()
    data = dict(date=DAY, end=DAY, level="L2", n_total=1, flow_map={"dates":DAYS},
                sectors=[dict(sector="甲",state="暗流",net_today=1,net5=4,n=12,ma5=63)],
                flow_rows=[dict(sector="甲",kind="行业",f1d=1,net5=4,n=12,net_seq=[1,1,1,0,1])])
    path.write_text(json.dumps(data))
    def stamp(when):
        os.utime(path, (when.timestamp(), when.timestamp()))
    late = NOW.replace(hour=20, minute=5)
    stamp(NOW.replace(hour=19,minute=28))
    assert not b.section(tmp_path,DAY,candidates=[],now=NOW)
    out = b.section(tmp_path,DAY,candidates=[],now=late)
    assert "板块诊断复核" in out and "由负转正" not in out
    stamp(datetime(2027,1,1,19,25,tzinfo=b.SHANGHAI))
    assert not b.section(tmp_path,DAY,candidates=[],now=late)


def test_evening_report_keeps_verified_empty_pool_without_promotion(tmp_path,monkeypatch):
    import app.config as config
    from app.nodes.closing_review import build_review
    group=dict(n=10,above=4)
    meta=dict(day=DAY,bounds=(20,100),ma5=group,ma20=group,
              size=dict.fromkeys(("微盘","中盘","大盘"),group),label="观察",
              signals=0,matched=0,excluded=0,qualified=0,rows=0,sample=10,
              factor_time="19:30",built="19:32",days=DAYS)
    state=SimpleNamespace(closing=dict(meta=meta,evidence={},focus=0,review_count=0),
                          trade_date=DAY,candidates=[],sector_stats=[],debate={},
                          market_regime=SimpleNamespace(can_open=False,label="中性",reason=""),
                          meta=SimpleNamespace(errors=[]))
    monkeypatch.setattr(config,"get_settings",lambda:SimpleNamespace(cache_dir=tmp_path))
    def read(cache,day,*,candidates):
        assert day==DAY and cache==tmp_path and candidates==[]
        return "### 板块诊断复核 · "+day
    monkeypatch.setattr(b,"section",read)
    text=build_review(state)
    assert "板块诊断复核" in text and "不递补" in text and "暂停开仓" in text
    monkeypatch.setattr(b,"section",lambda *a,**kw:1/0)
    text=build_review(state)
    assert "未取得通过核对的同日板块诊断" in text and "不递补" in text


def _staged(tmp_path):
    """Exercise the exact post-freeze overlay without changing the approved baseline."""
    import importlib.util
    import shutil

    path=Path("app/nodes/quick_report.py")
    target=tmp_path/path
    target.parent.mkdir(parents=True)
    shutil.copyfile(ROOT/path,target)
    if "def _full_close_sections(" not in target.read_text():
        subprocess.run(["git","apply","--unidiff-zero",str(ROOT/"docs/patches/SECTOR_BRIEF_20270101.patch")],
                       cwd=tmp_path,check=True)
    spec=importlib.util.spec_from_file_location("staged_quick",target)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(("session","suffix","news","use"),[
    ("post","完整版",True,True),("post","完整版",False,True),
    ("post","速报",True,False),("mid","",True,False),("pre","",False,False)])
def test_full_edition_only(tmp_path,monkeypatch,session,suffix,news,use):
    q=_staged(tmp_path)
    calls=[]
    monkeypatch.setattr(q,"get_settings",lambda:SimpleNamespace(cache_dir=tmp_path,report_dir=tmp_path))
    monkeypatch.setattr(q,"_fetch_news",lambda *a:pd.DataFrame())
    monkeypatch.setattr(q,"_fetch_notices",lambda *_:"测试" if news else "")
    for name in ("_fetch_research_reports","_fetch_web_news","_realtime_watch_section"):
        monkeypatch.setattr(q,name,lambda *_:"")
    monkeypatch.setattr(q,"_cached_evidence",lambda *_:"基准交易日 示例")
    monkeypatch.setattr(q,"_rotation_section",lambda *_:"## 原有讲盘")
    monkeypatch.setattr(b,"section",lambda *_:calls.append("brief") or "## 板块复盘")
    def model(*args,**kw):
        assert "板块复盘" not in repr((args,kw))
        calls.append("model")
        return "## 原判断"
    monkeypatch.setattr(q,"_generate_analysis",model)
    path,_,text=q.build_quick_report(session,DAY,suffix)
    assert Path(path).read_text()==text
    assert text.count("## 板块复盘")==calls.count("brief")==int(use)
    assert calls.count("model")==int(news)
    if use:
        assert text.index("板块复盘")<text.index("原有讲盘")
        monkeypatch.setattr(b,"section",lambda *_:1/0)
        missing=q._full_close_sections(q.get_settings(),DAY)
        assert missing.endswith("## 原有讲盘") and "不沿用旧榜" in missing
        monkeypatch.setattr(q,"_rotation_section",lambda *_:"")
        assert not q._full_close_sections(q.get_settings(),DAY)


def test_not_all_winners_have_broad_participation():
    title,_ = b._condition(dict(nets=[1],mid=.2,n=6,up=3))
    assert title=="上涨面未过半"


def test_two_day_comparisons_and_later_heat_writes(tmp_path, monkeypatch, dates):
    path=database(tmp_path)
    written=NOW.replace(hour=19).timestamp()
    os.utime(path,(written,written))
    monkeypatch.setattr(b,"fixed_table",lambda *_:pd.DataFrame({"ts_code":range(4000),"pct_chg":[1]*4000}))
    def values(a,d):
        if d<DAYS[-2]:
            raise ValueError
        return pd.Series([1]*5+[-1]*5 if d==DAY else [-1]*5+[-2]*5)
    monkeypatch.setattr(b,"money",values)
    monkeypatch.setattr(b,"_samples",lambda *_:{("industry","甲"):set(range(5)),
        ("industry","乙"):set(range(5,10))})
    out=b.section(tmp_path,DAY,now=NOW)
    assert "行业共 2 个可比，1 个由负转正，0 个由正转负，另有 1 个流出收窄但仍为负" in out
    assert "三日合计" not in out and "五日同股窗口不足" in out
    assert "历史复算" in out and "无法确认当时版本" in out
    assert "概念 0/2" in out and "### 概念" not in out
