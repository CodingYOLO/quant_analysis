"""Private watch-table regression checks. The owner and all data are synthetic."""
import asyncio
from datetime import datetime
import os
from pathlib import Path
import subprocess

from jinja2 import Environment, FileSystemLoader
import pandas as pd

from app.strategy import theme_focus_live as live
from app.web import mcp_readonly
from tests.test_theme_focus import CODES, NOW, T, frame

DAY = NOW.strftime("%Y%m%d")
WEEK = NOW.strftime("%GW%V")


def test_labels_are_static_and_private(frame, monkeypatch):
    from app.strategy import realtime_hub as hub
    from app.web.share import _PRIVATE_KEYS
    original = {"today": DAY, "watch": [dict(ts_code=CODES[i], no_quote=bool(i)) for i in (15, 1, 0)]}
    monkeypatch.setattr(hub, "concept_map", lambda: 1 / 0)
    result = live.personal_watch(original)
    assert [r["ts_code"] for r in result["watch"]] == [CODES[i] for i in (15, 1, 0)]
    assert result["watch"][0]["industry"] == "未报价组" and result["watch"][0]["concepts"] == []
    assert result["watch"][1]["concepts"] == ["题材"] and result["watch"][1]["industry"] == "软件"
    assert result["watch"][1]["industry_day"] == "20260615"
    assert result["watch"][1]["concept_week"] == WEEK
    assert "watch" in _PRIVATE_KEYS and result.keys() == original.keys()
    assert all("concepts" not in row for row in original["watch"])
    assert "watch" not in live.research({})["focus"]
    monkeypatch.setattr(live, "_read_maps", lambda *a, **kw: 1 / 0)
    monkeypatch.setattr(live, "_classify", lambda *a: 1 / 0)
    result["watch"][1]["concepts"].clear()
    assert live.personal_watch(original)["watch"][1]["concepts"] == ["题材"]


def test_selection_order_and_filter(frame):
    base = {CODES[0]}
    groups = {"乙":base, "甲":base, "更宽":set(CODES), "其他":set(CODES[1:])}
    assert live._classify(base, groups, {}) == {CODES[0]:(None, ("乙","甲","更宽"))}
    assert live.personal_watch({"watch":[dict(ts_code=CODES[0])]})["watch"][0]["concepts"]
    assert live.personal_watch({"watch":[dict(ts_code=CODES[11])]})["watch"][0]["concepts"] == []


def test_refresh_and_partial_coverage(frame, monkeypatch):
    root,_ = frame
    board={"today":DAY, "watch":[dict(ts_code=CODES[0])]}
    path=root/live.MAPS[0]/(WEEK+".parquet")
    assert live.personal_watch(board)["watch"][0]["concepts"] == ["题材"]
    stamp = path.stat().st_mtime_ns
    pd.DataFrame(dict(concept_name=["更新"]*10,member_code=CODES[:10])).to_parquet(path,index=False)
    os.utime(path, ns=(stamp,stamp))
    assert live.personal_watch(board)["watch"][0]["concepts"] == ["更新"]
    monkeypatch.setattr(mcp_readonly, "_session", lambda now: (None,None))
    partial=live.personal_watch(board)["watch"][0]
    assert partial["concepts"] == ["更新"] and partial["industry"] is None and partial["industry_day"] is None
    monkeypatch.setattr(mcp_readonly, "_session", lambda now: (True,"20260615"))
    os.utime(path,(T+1,T+1))
    partial=live.personal_watch(board)["watch"][0]
    assert not partial["concepts"] and partial["industry"] == "软件" and partial["concept_week"] is None
    assert "industry" not in live.personal_watch(dict(board,today="20260615"))["watch"][0]
    monkeypatch.setattr(live, "_input", lambda *a, **kw: 1/0)
    assert live.personal_watch(board) is board


def test_close_no_quotes_no_day_roll_forward(frame, monkeypatch):
    from app.strategy import tail_archive, realtime_hub as hub
    from app.web import main
    class AfterClose(datetime):
        @classmethod
        def now(cls,tz=None):
            return NOW.replace(hour=19).astimezone(tz)
    monkeypatch.setattr(live,"datetime",AfterClose)
    monkeypatch.setattr(mcp_readonly,"_session",lambda d:(True,DAY if d.hour>=15 else "20260615"))
    monkeypatch.setattr(mcp_readonly,"_sample",lambda *a:1/0)
    board=dict(today=DAY,watch=[dict(ts_code=CODES[1], no_quote=True, is_holding=True)])
    record=dict(ok=True,date=DAY,is_today=True,board=board)
    monkeypatch.setattr(tail_archive,"load_replay",lambda:record)
    monkeypatch.setattr(hub,"build_board_cached",lambda:board)
    monkeypatch.setattr(hub,"status",lambda:{})
    current=asyncio.run(main.api_realtime_board("owner"))
    shown=asyncio.run(main.api_realtime_replay("owner"))
    assert not current["theme_focus"]["available"]
    assert current["watch"]==shown["board"]["watch"]
    row=shown["board"]["watch"][0]
    assert row["industry_day"]=="20260615" and row["concept_week"]==WEEK and row["no_quote"]
    assert "concepts" not in board["watch"][0]
    record["is_today"]=False
    assert asyncio.run(main.api_realtime_replay("owner")) is record


def test_share_template_has_no_personal_filters():
    env=Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1]/"app/web/templates"),autoescape=True)
    for name, private in [("realtime.html",True),("realtime_share.html",False)]:
        doc=env.get_template(name).render(share_mode=not private,page="realtime",token="example")
        for key in ('id="rtWatchReset"', 'id="rtHold"', 'function watchConcepts', '行业板块</th><th>关联概念'):
            assert (key in doc) is private


def test_watch_filter_refresh_and_escape():
    env = Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1]/"app/web/templates"))
    js = env.get_template("_realtime_script.html").render(share_mode=False)
    start = js.index("const $=id=>document.getElementById(id);")
    routines = js[start:js.index("const lead=", start)] + js[js.index("let watchFilter="):js.index("function renderBattle(")]
    # Exercise the shipped event handlers without starting polling or any network activity.
    fixture = """
const assert=require('node:assert/strict');
const el=()=>({addEventListener(k,fn){this[k]=fn;}, contains(){return false;}});
const nodes={rtHold:el(),rtWatchReset:el(),rtWatchCount:el()};
const document={getElementById:id=>nodes[id]};
"""
    cases = r"""
const {rtHold:t,rtWatchReset:reset,rtWatchCount:count}=nodes;
function click(dataset,textContent='',pressed='false'){
  t.click({target:{closest:()=>({dataset,textContent,getAttribute:()=>pressed})}});
}
const a={ts_code:'A',name:'样本甲',industry:'机械',concepts:['甲','乙','光电'],pct_chg:2,outer_ratio:.54,is_holding:true};
const b={ts_code:'B',name:'样本乙',industry:'通信',concepts:['光电'],no_quote:true};
const c={ts_code:'C',name:'<svg>',industry:'机械',concepts:[],reason:'<img>'};
const rows=[a,b,c];
renderWatch(rows);
assert.match(t.innerHTML,/待接入/);
assert.match(t.innerHTML,/>\+1</);
assert.doesNotMatch(t.innerHTML,/<svg>|<img>|undefined/);
click({expand:'A'});
assert.match(t.innerHTML,/收起/);
renderWatch([c,b,a]);
assert.match(t.innerHTML,/收起/);
click({expand:'A'});
click({group:'concept'},'光电');
assert.equal(count.textContent,'2 / 3 只');
assert.equal(t.innerHTML.match(/aria-pressed="true">光电/g).length,2);
assert.doesNotMatch(t.innerHTML,/data-symbol="C"/);
renderWatch([c]);
assert.equal(reset.hidden,true);
renderWatch(rows);
click({group:'industry'},'机械');
assert.equal(count.textContent,'2 / 3 只');
assert.doesNotMatch(t.innerHTML,/data-symbol="B"/);
reset.click();
assert.equal(count.textContent,'3 只');
renderWatch([]);
assert.match(t.innerHTML,/colspan="7"/);
"""
    subprocess.run(["node"], input=fixture+routines+cases, text=True, check=True)
