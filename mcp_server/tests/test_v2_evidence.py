"""Synthetic inputs to the REAL validators. No account, connection or data files."""
from copy import deepcopy
import pytest

from mcp_server import batch_output as out
from mcp_server.tests.test_batch_output import batch, NOW, screening
from mcp_server.tests.test_dual_research import close_inputs, CONTEXT, SYMBOL
from mcp_server.tests.test_financial_tools import env


def daily():
    return dict(data_kind="REAL",source="Web Tushare closed daily cache",code=SYMBOL,
                frequency="D",adjustment="none",live=False,trade_date="2026-12-18",required_day="20261218",
                query_time=NOW.isoformat(),today_open=True,sessions=65,scopes=["daily_bars","daily_indicators"],
                generated_at="2026-12-18T16:00:00+08:00",
                bars=[dict(period_end=f"202612{day:02d}",open=i,high=i+.5,low=i-.5,close=i)
                      for i, day in enumerate((7,8,9,10,11,14,15,16,17,18),1)],
                indicators=dict(ma=dict(ma5=8,ma10=5.5,ma20=6,ma60=7),
                                macd_12_26_9=dict(dif=1,dea=2,hist=-2),
                                boll_20_2=dict(mid=6,lower=4,upper=8),
                                kdj_9_3_3=dict(k=50,d=60,j=30)))


def test_no_scope_escalation_and_consistency():
    value = daily()
    result = out.daily(value,SYMBOL,set(value["scopes"]),NOW)["structure"]
    assert result["ma5_ma10_verified"] and result["prior9_high"] == 9.5
    assert result["close_position"]=="above" and result["dif_vs_dea"]=="below"
    assert result["change_5_sessions_pct"] == 100
    for scope, secret in [("daily_bars","dif_vs_dea"),("daily_indicators","prior9_high")]:
        limited = dict(value,scopes=[scope])
        assert secret not in out.daily(limited,SYMBOL,{scope},NOW)["structure"]
    for kind,key in (("ma","ma5"),("ma","ma10"),("macd_12_26_9","hist"),("kdj_9_3_3","j")):
        changed=deepcopy(value)
        changed["indicators"][kind][key]+=.01
        with pytest.raises(ValueError):
            out.daily(changed,SYMBOL,set(value["scopes"]),NOW)


def test_participation_and_flow_do_not_have_the_same_denominator(env):
    raw=close_inputs(env)
    market=out.closed(env.api.last_close(),{"last_breadth"},env.now)
    sectors=out.closed(raw,{"close_industry","close_flow"},env.now)
    ctx=out.industry_context(market,sectors)
    assert market["down_per_up"]==3.95 and market["net_participation_pp"]==-59
    assert ctx["participation"]["positive_without_majority"]==["MOCK甲"]
    assert ctx["participation"]["positive_but_tail_negative"]==["MOCK甲"]
    assert ctx["participation"]["tail_matched"]==1
    a,b=ctx["leaders"]
    assert a["tail_sample_percent"]==80 and a["tail_balance"]=="期末净流出"
    assert a["tail_direction"]=="净额增加" and "tail_balance" not in b


def test_denominators_zero_or_invalid():
    assert out.breadth_metrics(dict(available=True,included=1,up=0,down=1,flat=0))["down_per_up"] is None
    with pytest.raises(ValueError):
        out.breadth_metrics(dict(available=True,included=2,up=0,down=1,flat=0))
    data=screening()
    result=out.count(data,NOW)
    assert result["match_percent_of_complete"]==9.5 and result["incomplete_rows"]==200
    data["screen"]["coverage"].update(complete_rows=0,factor_matches=0)
    assert out.count(data,NOW)["match_percent_of_complete"] is None


@pytest.mark.parametrize("age, comparable", [(11,True),(13,False),(301,False)])
def test_comparable_quotes(age,comparable):
    data=batch()
    data["rows"][1]["quote"]["ts"]=NOW.timestamp()-age
    comparison=out.quotes(data,[SYMBOL,"600002.SH"],NOW)["comparison"]
    assert comparison["available"] is comparable
    if comparable:
        assert comparison["spread_pp"] == 10
    else:
        assert "by_change" not in comparison
