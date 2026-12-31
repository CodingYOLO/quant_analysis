"""Only offline fixtures. Do not start report jobs, connect to a provider or send messages."""
import json
import os
from types import SimpleNamespace

import pandas as pd
import pytest

from app.nodes import rotation_story as story, quick_report as q
from app.web.report_reader import render_report
from app.notify.report_mail import render_alternatives
from tests.test_mcp_batch_release import STAMP, create_archive

DAY = '20261221'
PREV = '20261218'


def frame():
    return pd.DataFrame(dict(
        industry=['甲行业']*4+['乙行业']*4,
        name=list('甲乙丙丁戊己庚辛'), gap=[3]*4+[-1]*4,
        pct_chg=[-1,-2,-3,-4,4,3,2,-1], amount=[10000]*4+[20000,15000,9000,8000],
        net=[-.25]*4+[5,-1,-1,-1]), index=[f"60000{i}.SH" for i in range(8)])


def test_leader_vs_peers_and_price_only_tail():
    df = frame()
    old = df.assign(pct_chg=-df.pct_chg)
    lines, lead = story._rotation(df, ('14:27:12', df.pct_chg), old)
    text = '\n'.join(lines)
    assert lead == '乙行业' and '甲行业' in text and '从第 2 到第 1' in text
    assert '14:27:12' in text and '2/3 只上涨' in text
    assert '去掉它后 -3.00 亿' in text and '资金支持集中' in text
    assert '反向且成交额最大的 辛' in text and '却收 -1.00%' in text
    df.loc['600007.SH', 'net'] = float('nan')
    incomplete = '\n'.join(story._rotation(df,None,old)[0])
    assert '只有 3/4 只可核对大单' in incomplete and '资金支持集中' not in incomplete
    assert '有指数收红，多数股票却在下跌' in story._market(df,old,{'上证':.3})
    assert '尾盘同价配对不足' in story._rotation(df,('14:27:12',df.pct_chg.iloc[:5]),old)[0][-1]
    assert '行业有效样本不足' in story._rotation(df.assign(industry=None),None,None)[0][0]


def test_money_sign_reversal_tightening_and_missing():
    df = frame()
    old = pd.Series(-1., index=df.index)
    report = '\n'.join(story._funds(df,df,old))
    assert '流出收窄' in report and '由负转正' in report and '今日 -1.00 亿' in report
    old.iloc[0] = float('nan')
    report = '\n'.join(story._funds(df,df,old))
    assert '流出收窄' not in report and '前值未核齐' in report
    df.loc[df.index[1],'net'] = float('nan')
    report = '\n'.join(story._funds(df,df,old))
    assert '甲行业' not in report and '7/8' in report
    assert '不能判断资金方向' in story._funds(df.assign(net=float("nan")),df,old)[0]


def write(path, data):
    path.parent.mkdir(exist_ok=True)
    if isinstance(data,dict):
        path.write_text(json.dumps(data))
    else:
        data.to_parquet(path,index=False)
    os.utime(path,(STAMP.timestamp()-10,)*2)


def test_buckets_no_time_travel_or_future_alignment(tmp_path):
    a = story.Archive(tmp_path,STAMP,[DAY])
    path = tmp_path/'market_vol_curve'/f'{DAY}.json'
    write(path, {'1000':1e8,'1127':4e8,'1430':9e8})
    text = story._tempo(a)
    assert "11:27 档 4 亿" in text and '14:30 档 9 亿' in text and '较前' not in text
    write(path,{'1000':1e8,'1127':.5e8})
    with pytest.raises(ValueError):
        a.check()
    assert not story._tempo(story.Archive(tmp_path,STAMP,[DAY]))
    os.utime(path,(STAMP.timestamp()+1,)*2)
    assert not story._optional(story._tempo,story.Archive(tmp_path,STAMP,[DAY]))


def test_same_close_pairing_ignores_unverified_intraday_units(tmp_path):
    root, _, path, df = create_archive(tmp_path)
    df['tail_net_yi'] = 999999
    df['net_day_yi'] = 999999
    df['base_at'] = '14:26:01'
    df['tail_ret'] = 1.
    write(path,df)
    today = df.set_index('ts_code')[['close','prev_close']].rename(columns={'prev_close':'pre_close'})
    today.iloc[0,0] = 11
    at, tail = story._late(story.Archive(root,STAMP,[DAY]),today)
    assert at=='14:26:01' and len(tail)==999 and tail.max()==1
    df.loc[0,'base_at'] = '14:29:59'
    write(path,df)
    assert story._optional(story._late,story.Archive(root,STAMP,[DAY]),today) is None


def test_cached_full_close_keeps_prices_on_wrong_funds_or_index_day(tmp_path):
    root, *_ = create_archive(tmp_path)
    codes = [f"60{i:04d}.SH" for i in range(4000)]
    daily = pd.DataFrame(dict(ts_code=codes,trade_date=DAY,open=10,close=10.1,
                              pre_close=10,pct_chg=1,amount=1000))
    write(root/'tushare_daily'/f'{DAY}.parquet', daily)
    write(root/'tushare_stock_basic'/f'{DAY}.parquet',pd.DataFrame(dict(
        ts_code=codes,name='样本',industry=['甲']*2000+['乙']*2000)))
    write(root/'tushare_index_000001.SH'/f'{DAY}.parquet',
          pd.DataFrame([dict(ts_code='000001.SH',trade_date=PREV,pct_chg=-10)]))
    write(root/'tushare_moneyflow'/f'{DAY}.parquet',daily.assign(trade_date=PREV,
          buy_elg_amount=1,buy_lg_amount=1,sell_elg_amount=0,sell_lg_amount=0))
    text=story.build_story(root,DAY,now=STAMP)
    assert '4,000 涨' in text and '指数收盘缺档' in text and '大单数据未核实' in text
    assert '样本（' in text and 'PRIVATE' not in text and 'nan' not in text
    assert '今日盘面故事' in render_report(text)
    assert all('今日盘面故事' in v for v in render_alternatives(text))
    assert not story.build_story(root,PREV,now=STAMP)
    assert not story.build_story(root,DAY,now=STAMP.replace(hour=14))
    write(root/'tushare_daily'/f'{DAY}.parquet',daily.assign(trade_date=PREV))
    with pytest.raises(ValueError):
        story.build_story(root,DAY,now=STAMP)


@pytest.mark.parametrize("session,suffix,enabled,news",[
    ("post","完整版",True,True),("post","完整版",True,False),("post","速报",False,True),
    ("pre","",False,True),("mid","",False,True)])
def test_delivery_only_in_full_edition(monkeypatch,tmp_path,session,suffix,enabled,news):
    monkeypatch.setattr(q,'get_settings',lambda:SimpleNamespace(report_dir=tmp_path,cache_dir=tmp_path))
    monkeypatch.setattr(q,'_fetch_news',lambda *args:pd.DataFrame())
    for name in ('_fetch_research_reports','_fetch_web_news','_realtime_watch_section'):
        monkeypatch.setattr(q,name,lambda *args:'')
    monkeypatch.setattr(q,'_fetch_notices',lambda *args:'事件' if news else '')
    monkeypatch.setattr(q,'_cached_evidence',lambda *args:'基准交易日 示例')
    count=[]
    def generate(*args,**kwargs):
        count.append('model')
        assert '讲盘正文' not in str(kwargs)
        return '> 💡 **今日一句话摘要：** 原有标题内容'
    monkeypatch.setattr(q,'_generate_analysis',generate)
    monkeypatch.setattr(story,'build_story',lambda *_: count.append('story') or '## 讲盘正文')
    path,title,body=q.build_quick_report(session,DAY,suffix)
    assert count.count("model")==int(news) and count.count("story")==int(enabled)
    assert body.count("讲盘正文")==int(enabled) and (tmp_path/path).read_text()==body
    if news:
        assert "原有标题内容" in title
        if enabled:
            assert body.index('讲盘正文') < body.index('原有标题内容')


def test_failure_does_not_suppress_regular_report(monkeypatch):
    monkeypatch.setattr(story,'build_story',lambda *args:1/0)
    assert q._rotation_section(SimpleNamespace(cache_dir=None),DAY)==''
    full=q._build_prompt('post','盘后完整版','时间','',0,DAY)
    assert '写给想练盘感的人' in full and '严禁虚构' in full
    assert '写给想练盘感的人' not in q._build_prompt('post','盘后速报','时间','',0,DAY)


@pytest.mark.parametrize('last', [PREV, DAY])
def test_prompt_data_does_not_relabel_stale_indices(monkeypatch,last):
    from app.data import history_loader
    from app.strategy import market_extras
    monkeypatch.setattr(history_loader, 'load_price_matrix', lambda *a,**kw:())
    monkeypatch.setattr(market_extras, 'get_limit_analysis', lambda *_:None)
    monkeypatch.setattr(market_extras, 'get_margin_sentiment', lambda *_:None)
    def index(code,day):
        return pd.DataFrame({'ts_code':code,'trade_date':pd.bdate_range(end=last,periods=25).strftime('%Y%m%d'),
                             'close':100.,'pct_chg':1.})
    text=q._market_regime(DAY,SimpleNamespace(get_index_daily=index),pd.DataFrame(),1,1,10,10,50)
    assert ('上证指数：收' in text)==(last==DAY)
    assert ('创业板指：收' in text)==(last==DAY)


def test_full_local_story_links_market_rotation_flow_and_stock(tmp_path):
    root, _, path, base = create_archive(tmp_path)
    base["base_at"]="14:25:22"
    base["tail_ret"]=[-.4]*500+[.3]*500
    write(path,base)
    cal=pd.DataFrame({"cal_date":[PREV,"20261219","20261220",DAY],"is_open":[1,0,0,1]})
    write(root/"tushare_trade_cal"/"20261206_20270105.parquet",cal)
    codes=[f"60{i:04d}.SH" for i in range(4000)]
    names=["样本甲","样本乙"]+["其他"]*3998
    sector=["硬件"]*500+["软件"]*500+["其他行业"]*3000
    write(root/"tushare_stock_basic"/f"{DAY}.parquet",pd.DataFrame(
        dict(ts_code=codes,industry=sector,name=names)))
    write(root/"tushare_index_000001.SH"/f"{DAY}.parquet",
          pd.DataFrame([dict(ts_code='000001.SH',trade_date=DAY,pct_chg=1)]))
    for d in (PREV,DAY):
        pct=[1.]*500+[-1.]*3500 if d==DAY else [-1.]*500+[1.]*3500
        day=pd.DataFrame(dict(ts_code=codes,trade_date=d,open=[9.8]*500+[10.1]*3500,
                              pre_close=10.,close=10.,pct_chg=pct,amount=[300000]+[10000]*3999))
        # Close/previous-close must align with the independent archive.
        day["close"]=10*(1+day.pct_chg/100)
        write(root/"tushare_daily"/f"{d}.parquet",day)
        write(root/"tushare_moneyflow"/f"{d}.parquet",day[['ts_code','trade_date']].assign(
            buy_elg_amount=0.,sell_elg_amount=0.,buy_lg_amount=[20000. if d==DAY else 0.]+[0.]*3999,
            sell_lg_amount=1.))
    base["close"]=10*(1+base.pct_chg/100)
    write(path,base)
    text=story.build_story(root,DAY,now=STAMP)
    # Two industries share first place on the prior day. The third ranks 3, not 2.
    for part in ('上证+1.00%', '多数股票却在下跌','从第 3 到第 1','样本甲','去掉它后 -0.05 亿',
                 '资金支持集中','由负转正','14:25:22','最后一段却在回落','如果今天硬件',
                 '比市场高 87.5 个百分点','涨的是一群股票'):
        assert part in text
    assert 'PRIVATE' not in text
