"""Offline checks for the family board. All prices, memberships and sessions are fixtures."""
import copy
import json
import re
import subprocess
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.templating import Jinja2Templates

from app.strategy import realtime_hub as hub, theme_focus as calc, theme_focus_live as live
from app.web import share
from tests.test_theme_focus import CODES, DOM_DRIVER, NOW, T, data, factor, frame, render_focus, wire


@pytest.fixture
def board(monkeypatch):
    cfg = SimpleNamespace(share_password="offline", share_token="fixture")
    monkeypatch.setattr(share, "get_settings", lambda: cfg)
    app = FastAPI()
    share.register(app, Jinja2Templates(directory="app/web/templates"))
    cached = dict(ok=True, live=True, session="continuous", today=NOW.strftime("%Y%m%d"),
                  sectors=["market"], theme_focus={"desk": "private"}, desk="private",
                  watch=["private"], battle=["private"], flow_picks=["private"])
    monkeypatch.setattr(hub, "build_board_cached", lambda: cached)
    monkeypatch.setattr(hub, "status", lambda: dict(live=True))
    with TestClient(app) as client:
        client.cookies.set(share._COOKIE, share._sign(int(time.time()) + 120))
        yield client, cached


PATH = "/s/fixture/api/board"


def test_gate_precedes_market_work(board, monkeypatch):
    client, _ = board
    monkeypatch.setattr(share, "_shared_themes", lambda *_: pytest.fail("unauthorized calculation"))
    monkeypatch.setattr(hub, "build_board_cached", lambda: pytest.fail("unauthorized board"))
    assert client.get("/s/invalid/api/board").status_code == 404
    client.cookies.clear()
    assert client.get(PATH).status_code == 401
    client.cookies.set(share._COOKIE, share._sign(int(time.time()) - 1))
    assert client.get(PATH).status_code == 401
    assert 'id="themeFocus"' not in client.get("/s/fixture").text


def test_owner_and_shared_render_from_same_inputs_without_cross_contamination(frame, board, monkeypatch):
    client, cached = board
    initial = copy.deepcopy(cached)
    owner = live.board_focus([dict(ts_code=CODES[0])])
    assert owner["desk"] and owner["rows"][0]["stocks"]
    before = copy.deepcopy(owner)
    monkeypatch.setattr(calc, "shortlist", lambda *a: pytest.fail("share cannot select stocks"))
    monkeypatch.setattr(live, "personal_watch", lambda *a: pytest.fail("share cannot use watch"))
    out = client.get(PATH)
    assert out.status_code == 200 and "no-store" in out.headers["cache-control"]
    assert "private" not in out.text and "desk" not in out.text and "stocks" not in out.text
    assert 'id="themeFocus"' in client.get("/s/fixture").text
    view = out.json()["theme_focus"]
    assert view["available"] and view["sample"] == 10
    assert view["as_of"] == NOW.strftime("%Y-%m-%d %H:%M:%S")
    assert view["market"] == owner["market"] and view["sectors"] == owner["sectors"]
    assert view["rows"][0] == {k:v for k,v in owner["rows"][0].items() if k != "stocks"}
    assert view["industries"]["软件"][0]["up"] == 10
    assert not any(c in out.text for c in CODES)
    assert "maps" not in view and "gains" not in view and "stocks" not in str(live._share_page)
    assert owner == before and initial == cached
    assert not live._frames
    monkeypatch.setattr(live, "_build", lambda *a, **kw: pytest.fail("unexpected cache eviction"))
    assert client.get(PATH).json()["theme_focus"] == view
    assert live.board_focus([dict(ts_code=CODES[0])]) is owner
    with pytest.raises(ValueError):
        live.board_focus([], shared=True)


def test_project_each_nested_aggregate_and_nothing_else(frame):
    view = copy.deepcopy(live.board_focus())
    view["watch"] = view["desk"] = "private"
    view["industries"]["private"] = []
    rows = [view["market"], *view["sectors"], *view["rows"], *view["industries"]["软件"]]
    for row in rows:
        row["future_field"] = {"detail": "private"}
        row["windows"]["5"] = dict(n=10, seconds=302, change=.2, breadth=0,
                                    strength=.1, raw="private")
        row["windows"]["60"] = "private"
    view["rows"][0]["breadth_compare"]["extra"] = "private"
    public = share._theme_summary(view)
    assert "private" not in str(public) and "stocks" not in str(public)
    assert public["rows"][0]["windows"]["5"]["breadth"] == 0
    assert public["industries"]["软件"][0]["windows"]["5"]["seconds"] == 302
    assert "private" in str(view)
    view["rows"][0]["avg"] = {"nested": "private"}
    with pytest.raises(ValueError):
        share._theme_summary(view)


@pytest.mark.parametrize("state", [
    {"session": "auction"}, {"session": "closed"}, {"lunch": True},
    {"live": False}, {"_replay_date": "previous"},
])
def test_inactive_share_does_not_compute(board, state, monkeypatch):
    client, cached = board
    cached.update(state)
    monkeypatch.setattr(share, "_shared_themes", lambda *_: pytest.fail("off-session calculation"))
    out = client.get(PATH).json()
    assert out["ok"] and not out["theme_focus"]["available"]
    assert "private" not in str(out)


def test_verified_source_lost_or_calculation_failed(frame, board, monkeypatch):
    client, _ = board
    assert client.get(PATH).json()["theme_focus"]["available"]
    frame[1]["status"]["freshness"] = "stale"
    assert not client.get(PATH).json()["theme_focus"]["available"]
    assert live._share_page is None
    def broken(today, seen):
        raise ValueError("private")
    monkeypatch.setattr(share, "_shared_themes", broken)
    result = client.get(PATH).json()
    assert result["ok"] and result["sectors"] == ["market"]
    assert not result["theme_focus"]["available"] and "private" not in str(result)


def test_wrong_board_day_does_not_show_prices(frame, board):
    client, cached = board
    cached["today"] = "20260615"
    out = client.get(PATH).json()
    assert out["ok"] and not out["theme_focus"]["available"]
    assert "rows" not in out["theme_focus"]


def test_shared_missing_industry_does_not_hide_valid_themes(frame, board):
    client, _ = board
    assert client.get(PATH).json()["theme_focus"]["sectors"]
    (frame[0]/"factor_table"/"20260615_v45.parquet").unlink()
    view = client.get(PATH).json()["theme_focus"]
    assert view["available"] and view["rows"] and view["market"]
    assert view["factor_day"] is None and not view["industries"] and not view["sectors"]


def test_share_drilldown_and_loss_of_window():
    prices = data([9, 8, 7, -1, -1, -1, -1, -1, 0, 0] + [1]*10)
    factors = {c:factor(c, "甲行业" if i < 10 else "乙行业") for i, c in enumerate(prices)}
    groups = {"集中": CODES[:10], "扩散": CODES[10:20]}
    windows = {5: (300, dict.fromkeys(prices, 1)), 15: (900, dict.fromkeys(prices, 0))}
    view = live.calculate(wire.selection({}), prices, groups, factors, windows, page=True, stocks=False)
    view.update(stamp=T, as_of="10:15", oldest=T-1, week="示例", sample=len(prices), factor_day="示例")
    view["market"]["snapshot"] = 24
    doc = render_focus(shared=True)
    assert all(text not in doc for text in ("回踩", "/stock?", "r.stocks", "fetch(", "innerHTML"))
    code = re.search(r"<script>(.*?)</script>", doc, re.S).group(1)
    check = r"""
window.renderThemeFocus({theme_focus:view});
assert.match(nodes.tfBreadth.text,/市场样本均涨.*上涨 65.0%/);
assert.equal(nodes.tfCards.children.length,2);
assert.match(nodes.tfCards.text,/去前三后未涨/);
nodes.tfCompare.open=true;
nodes.tfOrder.value='up'; nodes.tfOrder.onchange();
assert.match(nodes.tfSectorTable.children[0].text,/乙行业/);
nodes.tfSectorTable.children[1].children[0].children[0].onclick();
assert.match(nodes.tfStatus.text,/甲行业.*交集/);
nodes.tfCards.children[0].onclick();
assert.match(nodes.tfDetail.text,/集中.*上涨 30.0%/);
assert.match(nodes.tfDetail.text,/近 5 分.*近 15 分.*近 30 分.*—/);
assert.doesNotMatch(nodes.tfDetail.text,/回踩|领涨|趋势补充/);
window.renderThemeFocus({theme_focus:{...view,stamp:view.stamp+1,industries:{},sectors:[]}});
assert.match(nodes.tfStatus.text,/已切回跨行业/);
window.renderThemeFocus({theme_focus:{available:false,reason:'等待更新'}});
assert.equal(nodes.tfBody.hidden,true);
assert.equal(nodes.tfCards.text+nodes.tfBreadth.text+nodes.tfDetail.text+nodes.tfTable.text,'');
"""
    subprocess.run(["node"], input=DOM_DRIVER + code + "\nconst view=" +
                   json.dumps(share._theme_summary(view)) + ";" + check, text=True, check=True)


def test_same_stamp_only_suppresses_verified_repeat(frame, board):
    client, cached = board
    fresh = client.get(PATH).json()["theme_focus"]
    headers = {"X-Theme-Stamp": str(int(fresh["stamp"]))}
    again = client.get(PATH, headers=headers).json()
    assert again["theme_focus"] == {"same_stamp": T}
    assert again["sectors"] == ["market"]
    # Another tab and an unknown revision must receive a full result.
    assert client.get(PATH).json()["theme_focus"] == fresh
    assert client.get(PATH, headers={"X-Theme-Stamp":"older"}).json()["theme_focus"] == fresh
    cached["today"] = "20260615"
    assert not client.get(PATH, headers=headers).json()["theme_focus"]["available"]
    cached["today"] = NOW.strftime("%Y%m%d")
    frame[1]["status"]["source"] = "other"
    assert not client.get(PATH, headers=headers).json()["theme_focus"]["available"]
    client.cookies.clear()
    assert client.get(PATH, headers=headers).status_code == 401


def test_browser_reuses_only_same_still_visible_snapshot():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1]/"app/web/templates/_realtime_script.html").read_text()
    funcs = src[src.index("function clearThemeSnapshot()"):src.index("async function tick()")]
    code = """
const assert=require('node:assert/strict'), window={}, RT_API='/fixture';
let _lastBoard=null, SHARE_MODE=true, sent, result;
const fetch=async (url,options)=>{ sent=options?.headers?.['X-Theme-Stamp'];return {json:async()=>result}; };
(async()=>{
  const first={available:true,stamp:123.125};
  result={ok:true,theme_focus:first}; _lastBoard=await readBoard();
  assert.equal(sent,undefined);
  result={ok:true,theme_focus:{same_stamp:123.125}};
  _lastBoard=await readBoard();assert.equal(sent,'123.125');assert.equal(_lastBoard.theme_focus,first);
  result={ok:true,theme_focus:{same_stamp:123.125}};
  const late=readBoard(); clearThemeSnapshot();
  assert.equal((await late).theme_focus,null);
  result={ok:true,theme_focus:first};_lastBoard=await readBoard();assert.equal(sent,undefined);
  result={ok:true,theme_focus:{same_stamp:124}};assert.equal((await readBoard()).theme_focus,null);
  SHARE_MODE=false;
  result={ok:true,theme_focus:first};await readBoard();assert.equal(sent,undefined);
})().catch(err=>{console.error(err);process.exitCode=1;});
"""
    subprocess.run(["node"], input=funcs+code, text=True, check=True)
