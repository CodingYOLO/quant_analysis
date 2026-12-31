"""Offline web tests only. All quotations, codes and owners are fixtures."""
from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess

from jinja2 import Environment, FileSystemLoader
import pytest

from app.strategy import intraday_desk as desk, theme_focus_live as live
from tests.test_theme_focus import CODES, NOW, T, data, factor, frame
from tests.test_mcp_batch_release import create_archive, STAMP

TEMPLATES = Path(__file__).resolve().parents[1]/"app/web/templates"


def test_watch_isolated_no_writes_no_real_mcp_and_version_change(frame):
    root, body=frame
    folder=root/"watch_levels_detail"
    wt=[dict(ts_code=CODES[0], owner="PRIVATE", cost=103, is_holding=True)]*2+[None,{}]
    assert not folder.exists()
    first=live.board_focus(wt)["desk"]
    assert not folder.exists() and list(first["watch"])==CODES[:1]
    assert "PRIVATE" not in json.dumps(first)
    assert first["watch"][CODES[0]]["support"] is None and first["total"]==10
    assert live.board_focus([])["desk"]["watch"]=={}
    assert "desk" not in live.board_focus()
    assert "desk" not in live.research({})["focus"]
    assert not live._frames
    folder.mkdir()
    file=folder/'20260615__stable.json'
    for price in (9.2,9.4):
        file.write_text(json.dumps({CODES[0]:dict(eod_close=10,sup_price=price,res_price=11.1)}))
        os.utime(file,(T-3800,T-3800))
        view=live.board_focus(wt)["desk"]
        assert view["revision"]!=first["revision"]
        assert view["watch"][CODES[0]]["support"]==price
        first=view
    assert list(live.board_focus([dict(ts_code=CODES[2])])["desk"]["watch"])==CODES[2:3]
    old=desk.levels_version(root,'20260615')
    file.write_text('{"broken":')
    assert not desk.levels_at(old,'20260615',NOW)
    assert live.board_focus(wt)["desk"]["watch"][CODES[0]]["support"] is None
    assert not live._frames


def test_optional_weekly_map_does_not_disable_personal_prices(frame):
    root,_=frame
    for folder in live.MAPS:
        for file in (root/folder).glob("*.parquet"):
            os.utime(file,(T+100,T+100))
    result=live.board_focus([])
    assert result["price_only"] and not result["available"]
    assert result["market"]["n"]==10 and result["sectors"] and not result["rows"]
    assert result["desk"]["total"]==10
    assert not live.board_focus()["available"]
    with pytest.raises(ValueError):
        live.research({})
    live.record()
    assert not live._frames


def test_fault_isolation(frame,monkeypatch):
    def fail(*a):
        raise OSError
    monkeypatch.setattr(desk,"project",fail)
    result=live.board_focus([])
    assert result["available"] and result["rows"] and "desk" not in result


def test_stale_reference_and_bid_ask(tmp_path):
    folder=tmp_path/'watch_levels_detail'
    folder.mkdir()
    file=folder/'20260615__stable.json'
    file.write_text('{"example":1}')
    for seconds in (T-86400,T+1):
        os.utime(file,(seconds,seconds))
        assert not desk.levels_at(desk.levels_version(tmp_path,'20260615'),'20260615',NOW)
    file.rename(folder/'other')
    file.symlink_to(folder/'other')
    assert not desk.levels_version(tmp_path,'20260615')
    assert desk._spread(dict(ask_px=[10.01],bid_px=[9.99]))==20
    for bid in ([],[0],[10.03],None,[float('nan')]):
        assert desk._spread(dict(ask_px=[10.01],bid_px=bid)) is None


def test_radar_level_alignment_price_only_and_stale_quote():
    prices=data([1]*len(CODES))
    factors={c:factor(c) for c in prices}
    for i,c in enumerate(CODES):
        factors[c]["rps120"]=75+i
    old=dict.fromkeys(CODES,.5)
    prices[CODES[0]]["ts"]=T-15.01
    factors[CODES[1]]["close"]=9
    prices[CODES[2]]["low"]=9.98
    prices[CODES[3]].update(price=9.89,pct_chg=-1.1)
    prices[CODES[4]].update(low=9.9,price=9.9,pct_chg=-1)
    prices[CODES[5]].update(price=10.2,pct_chg=2)
    levels={c:dict(sup_price=9.95,eod_close=10,res_price=10.15) for c in (CODES[3],CODES[5])}
    levels[CODES[1]]=dict(eod_close=9, sup_price=8.8)
    b=dict(sectors=[dict(name="软件",avg=.6)])
    view=desk.project(prices,factors,{5:(312,old)},b,CODES,levels,T)
    w=view["watch"]
    assert CODES[0] not in w and view["recent"]==23 and view["aligned"]==22
    assert w[CODES[1]]["ma"] is None and w[CODES[1]]["support"] is None
    assert w[CODES[2]]["state"]!="日内触线收回"
    assert w[CODES[3]]["state"]=="失守前支撑" and w[CODES[4]]["state"]=="正在触线"
    assert w[CODES[5]]["state"]=="到达前压力" and w[CODES[6]]["state"]=="日内触线收回"
    assert w[CODES[6]]["relative"]==.4 and w[CODES[6]]["moves"]=={"5":.5}
    assert view["total"]>12 and [c["code"] for c in view["candidates"]]==CODES[:-13:-1]
    assert all("volume" not in c for c in view["candidates"])
    assert not any(key in json.dumps(view) for key in ("net_yi","outer","inner","flow"))


def test_previous_close_watchlist_no_lookahead_or_survivor_bias(tmp_path):
    root,board,path,df=create_archive(tmp_path)
    day="20261221"
    df["name"]="示例"
    df["base_at"]="14:25:08"
    df["tail_ret"]=1.
    df["amount"]=4000.
    def save():
        df.to_parquet(path)
        os.utime(path,(STAMP.timestamp()-30,)*2)
        return desk.prior_version(root,day)
    prices=data([1,0,-2,-.2,1,1])
    prices[CODES[4]]["prev_close"]=9
    prices[CODES[5]]["ts"]=T-16
    version=save()
    pool=desk.follow_prior(root,day,version,prices,T)
    assert pool["total"]==pool["n"]==1000 and pool["start"]=="14:25:08"
    assert [r["code"] for r in pool["rows"]]==CODES[:12]
    assert [r["state"] for r in pool["rows"][:6]]==["继续上行","持平","已回吐","部分回吐","昨收不符","无新报价"]
    assert "PRIVATE" not in json.dumps(pool)
    df.loc[2,"base_at"]="14:34:10"
    revised=save()
    assert desk.follow_prior(root,day,version,prices,T) is None
    assert desk.follow_prior(root,day,revised,prices,T) is None
    df["base_at"]="14:25:00"
    df.loc[:500,"tail_ret"]=None
    assert desk.follow_prior(root,day,save(),prices,T) is None


def test_personal_only_and_no_second_network_or_browser_storage():
    env=Environment(loader=FileSystemLoader(TEMPLATES),autoescape=True)
    tpl=env.get_template("_realtime_content.html")
    assert 'id="intradayDesk"' in tpl.render(share_mode=False)
    assert 'id="intradayDesk"' not in tpl.render(share_mode=True)
    source=env.get_template("_realtime_desk.html").render()
    assert not any(k in source for k in ("fetch(","localStorage","sessionStorage","innerHTML","WebSocket","eval("))


def test_window_logic_under_real_js_runtime():
    source=(TEMPLATES/'_desk_state.html').read_text().split('<script>')[1].split('</script>')[0]
    script='global.window={};'+source+(Path(__file__).parent/"intraday_desk_cases.js").read_text()
    subprocess.run(["node"], input=script, text=True, check=True, timeout=10)


def test_offline_retention_not_live_or_speed_as_net():
    from app.strategy.desk_rotation import summarize
    times=[T-300+30*i for i in range(11)]
    sector=dict(paired=8,mapped=10,mean_pct=list(range(11)),active_yi=[0,-1,-2,-3,-4,-5,-4,-3,-2,-1,-.5])
    ok=dict(units_verified=True,cohort_verified=True,as_of=T)
    assert summarize(times,sector,5,as_of=T) is None
    assert summarize(times,sector,5,as_of=T,units_verified=True) is None
    x=summarize(times,sector,5,**ok)
    assert x['pace']=='后段速度转正' and x['net']=='窗口净流出' and x['change']['price_up_net_down']
    assert x["path"]["retained_pct"] is None
    sector["active_yi"]=[0,1,2,3,4,5,4,3,2,1,-1]
    y=summarize(times,sector,5,**ok)
    assert y['path']['retained_pct']==-20 and y['path']['negative_after_gain']
    for invalid in (dict(paired=2),dict(active_yi=[0,1]),dict(active_yi=[5]*11)):
        assert not summarize(times,sector|invalid,5,**ok)
    for seq in ([T-300,T],times[:4]+times[5:],times[::-1],[v+2 for v in times]):
        assert summarize(seq,sector,5,**ok) is None
    assert 'desk_rotation' not in (TEMPLATES.parents[1]/'strategy/theme_focus_live.py').read_text()


def test_quote_ages_boundaries_and_sample(frame, monkeypatch):
    from app.web import mcp_readonly
    _, body = frame
    rows = list(data([1]*10).values())
    for row, age in zip(rows, (0, 15, 15.01, 60, 60.01, 235, 295, 295.01, -1, 2)):
        row['ts'] = T - age
    rows[-1]['vol'] = 0
    rows[5]['name'] = '<img src=x>'
    monkeypatch.setattr(mcp_readonly, '_sample', lambda kind: (rows, body))
    view = live.board_focus([dict(ts_code=c) for c in CODES[:10]])
    desk_view = view['desk']
    q = desk_view['quote_ages']
    assert view['market']['n'] == 7 and desk_view['recent'] == q['fresh'] == 2
    assert q['slow'] == 2 and q['old'] == 3
    assert [r['seconds'] for r in q['delayed']] == [295, 235, 61, 60, 16]
    assert q['personal'] == dict(zip(CODES[2:7], [16, 60, 61, 235, 295]))
    assert not set(desk_view['watch']).intersection(q['personal'])
    assert '<img' not in json.dumps(q)
    assert all(set(r) == {'code', 'name', 'seconds'} for r in q['delayed'])
    assert 'quote_ages' not in json.dumps(live.board_focus(shared=True))
    assert 'quote_ages' not in json.dumps(live.research({}))
    assert 'dkQuotes' not in Environment(loader=FileSystemLoader(TEMPLATES)).get_template(
        '_realtime_content.html').render(share_mode=True)


def test_quote_ages_large_cohort_keeps_every_personal_exception():
    prices = {f'{600000+i}.SH': dict(ts=T-61-i%232) for i in range(1000)}
    prices.update({f'{601000+i}.SH': dict(ts=T-16-i%45) for i in range(90)})
    q = desk._quote_ages(prices, {}, {'600000.SH', '601000.SH'}, T)
    assert q['old'] == 1000 and q['slow'] == 90 and q['fresh'] == 0
    assert q['personal'] == {'600000.SH': 61, '601000.SH': 16}
    assert len(q['delayed']) == 100
    assert sum(r['seconds'] > 60 for r in q['delayed']) == 50
    assert q['delayed'][0]['seconds'] == 292 and q['delayed'][50]['seconds'] == 60
