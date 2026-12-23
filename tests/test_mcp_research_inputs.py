"""Isolated MOCK inputs. No site connection, data subscription or database."""
from datetime import datetime, timedelta

import pandas as pd
import pytest

from app.backtest import factor_efficacy
from app.strategy.mcp_p1_local import indicator_snapshot
from mcp_server import minute_study as minute, research_evidence as ev
from mcp_server.p0_preview import SHANGHAI

NOW = datetime(2026,12,23,13,17,tzinfo=SHANGHAI)
CODE = "600001.SH"


def mock(**cols):
    frame = pd.DataFrame(cols)
    frame.attrs["data_kind"] = "MOCK"
    return frame


def bars(days, end):
    index=minute._grid(days,end)
    frame=mock(ts_code=[CODE]*len(index),open=10,close=11,low=9,high=12,vol=100,amount=1050)
    frame.index=index
    frame.attrs["layout"]="exchange_minute_end_unadjusted_shares_cny"
    return frame


def test_minute_boundaries_never_bridge_lunch_or_a_gap():
    days=["20261223"]
    df=bars(days,NOW)
    df.loc[df.index.hour==13,"low"]=8
    def read():
        return minute.study_minutes(df,CODE,days,through=NOW,now=NOW)["periods"]
    items=read()
    assert items[1]["count"]==137
    assert items[5]["count"]==27 and items[5]["skipped_partial_minutes"]==2
    assert items[15]["latest"]["vol"]==1500 and items[15]["latest"]["low"]==8
    assert items[30]["latest"]["low"]==9 and "11:30" in items[60]["end"]
    assert items[60]["indicators"]["macd_12_26_9"] is None
    assert items[5]["indicators"]["ma"]["ma60"] is None
    assert items[1]["indicators"]==indicator_snapshot(df)
    df.iloc[3,df.columns.get_loc("amount")]=2000
    with pytest.raises(ValueError):
        read()
    df=bars(days,NOW).drop(df.index[10])
    with pytest.raises(ValueError):
        read()
    df=bars(days,NOW)
    df.attrs["layout"]="cumulative_personal_snapshot"
    with pytest.raises(ValueError):
        read()


def test_minute_multi_session_indicators_and_future_cutoff():
    end=NOW.replace(hour=15,minute=0)
    days=pd.bdate_range(end=end.date(),periods=15).strftime("%Y%m%d").tolist()
    df=bars(days,end)
    df.ts_code="510300.SH"
    result=minute.study_minutes(df,"510300.SH",days,through=end,now=end)
    assert result["data_kind"]=="MOCK" and result["periods"][60]["count"]==60
    assert result["periods"][60]["indicators"]["ma"]["ma60"]==11
    assert result["periods"][60]["indicators"]["macd_12_26_9"]["hist"]==0
    with pytest.raises(ValueError):
        minute.study_minutes(df,"510300.SH",days,through=end,now=NOW)


def test_rotation_negative_improvement_and_inconsistent_frames():
    frames=[]
    for i in range(5):
        at=NOW-timedelta(minutes=4-i)
        frames.append(dict(data_kind="MOCK",source="L1_paired",pair_version="same",sample_at=at,
                           oldest_flow_at=at-timedelta(seconds=5),net_yi={"甲":i-5,"乙":10-i}))
    def read():
        return ev.intraday_rotation(frames,NOW,trade_day=True)
    result=read()
    assert result["improving_but_negative"]==1 and result["most_reduced"][0]["industry"]=="乙"
    for bad in (dict(source="fallback"),dict(pair_version="different"),dict(net_yi={"甲":0}),
                dict(oldest_flow_at=NOW-timedelta(minutes=10)),dict(sample_at=NOW+timedelta(seconds=1))):
        good=frames[-1]
        frames[-1]=dict(good,**bad)
        with pytest.raises(ValueError):
            read()
        frames[-1]=good
    with pytest.raises(ValueError):
        ev.intraday_rotation(frames,NOW,trade_day=False)
    del frames[2]
    with pytest.raises(ValueError):
        read()


def test_leverage_uses_balance_date_and_matching_units():
    days=pd.bdate_range(end=NOW.date(),periods=11).strftime("%Y%m%d").tolist()
    balances=mock(ts_code=CODE,trade_date=days,rzye=[1e8]*10+[1.1e8],rzmre=1e7,rqye=1e6)
    daily=mock(ts_code=CODE,trade_date=days,close=[10]*10+[9],amount=100000)
    basic=mock(ts_code=[CODE],trade_date=days[-1],circ_mv=100000)
    result=ev.margin(CODE,days,balances,daily,basic)
    assert result["stock_pct"]==-10 and result["financing_pct"]==result["financing_buy_share_pct"]==10
    assert result["financing_to_float_pct"]==11 and result["lending_balance_change_yi"]==0
    basic.trade_date=days[-2]
    with pytest.raises(ValueError):
        ev.margin(CODE,days,balances,daily,basic)


def test_macro_no_stale_unreleased_or_expired_contributions():
    entries=["A","B","C","D"]
    meta={k:dict(freq="daily",direction=-1,weight=1,layer="L0_liquidity") for k in entries}
    frame=mock(trade_date="20261223",code=entries,value=1,pctile=30,is_stale=[0,1,0,0],
               as_of="20261223",released_at=[NOW,NOW,NOW+timedelta(hours=1),NOW-timedelta(hours=1)],
               due_at=[NOW+timedelta(hours=3)]*3+[NOW])
    result=ev.macro(frame,meta,"20261223",now=NOW)
    assert result["excluded"]==3 and result["layers"][0]["score"]==70
    assert result["layers"][0]["n_part"]==1 and result["layers"][0]["n_total"]==4
    assert result["layers"][1]["score"] is None


def test_news_only_counts_and_no_fabricated_causation():
    df=mock(标题=["SECRET减持","SECRET减持","正常","更早停牌"],
            发布时间=[NOW,NOW,NOW,NOW-timedelta(days=1)])
    result=ev.news_risk(df,start=NOW-timedelta(hours=1),end=NOW,now=NOW)
    assert result["sample"]==2 and result["flagged"]==1 and result["terms"]==["减持"]
    assert "SECRET" not in str(result)
    df.loc[0,"发布时间"]=NOW+timedelta(seconds=1)
    with pytest.raises(ValueError):
        ev.news_risk(df,start=NOW-timedelta(hours=1),end=NOW,now=NOW)


def test_factor_history_respects_forward_buffer_and_insufficient_samples():
    days=pd.bdate_range(end=NOW.date(),periods=101).strftime("%Y%m%d").tolist()
    row=dict(factor="rps120",h5=factor_efficacy._agg_factor([.1,-.05]*5,[.1]*10),
             h10=factor_efficacy._agg_factor([.3]*5,[.5]*5))
    report=factor_efficacy._assemble(days[-1],[row],10,days[0],days[-1])
    def read():
        return ev.factor_history(report,"rps120",days,data_kind="MOCK")["horizons"]
    assert read()[5]["mean_ic"]==.025 and read()[10]==dict(periods=5,sufficient=False)
    report["meta"]["date_range"]=days[1]+"→"+days[-1]
    with pytest.raises(ValueError):
        read()


def test_site_resonance_discards_private_fields_and_future_earnings():
    day="20261222"
    codes=[f"60000{i}.SH" for i in range(7)]
    rows=[dict(ts_code=c,trade_date=day,theme_heat=i,inst_net_yi=i,name="SECRET") for i,c in enumerate(codes)]
    levels={c:dict(trade_date=day,position=dict(state="in")) for c in codes}
    fin={c:dict(ann_date=day,roe=10,yoy=10) for c in codes}
    def read():
        return ev.resonance(rows,levels,fin,day=day,data_kind="MOCK")
    assert len(read()["top"])==5 and read()["top"][0]["hits"]==4 and "SECRET" not in str(read())
    fin[codes[0]]["ann_date"]="20261223"
    with pytest.raises(ValueError):
        read()
