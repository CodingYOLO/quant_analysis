"""Isolated calculation fixtures. Not a registration or a data availability claim."""
from datetime import timedelta
import sqlite3

import pandas as pd
import pytest

from app.strategy.mcp_p1_local import indicator_snapshot
from mcp_server import minute_study, v3_etf, v3_flow, v3_series
from tests.test_mcp_research_inputs import bars, CODE, NOW


def test_minute_sequence_causal_warmup_and_incomplete_last_bar():
    days=["20261223"]
    frame=bars(days,NOW)
    frame["close"]=[10+.1*(i%9) for i in range(len(frame))]
    by_period=minute_study.study_minutes(frame,CODE,days,through=NOW,now=NOW,limit=120)["periods"]
    rows=by_period[1]["history"]
    for i in (0,24,66,-1):
        row=rows[i]
        prefix=frame.loc[:pd.Timestamp(row["end"])]
        snap=indicator_snapshot(prefix)
        for field in ("ma","kdj_9_3_3","boll_20_2","macd_12_26_9"):
            if row["indicators"][field] is not None:
                assert row["indicators"][field]==snap[field]
    assert by_period[5]["history"][-1]["end"].endswith("13:15:00+08:00")
    assert by_period[60]["skipped_partial_minutes"]==17
    assert by_period[60]["history"][-1]["indicators"]["kdj_9_3_3"] is None
    with pytest.raises(ValueError):
        minute_study.study_minutes(frame,CODE,days,through=NOW,now=NOW,limit=True)


def test_intraday_same_sample_peak_retracement_and_negative_baseline():
    frames=[]
    for i,net in enumerate([-5,-1,-2,-3]):
        t=NOW-timedelta(seconds=30*(3-i))
        frames.append(dict(data_kind="MOCK",source="L1_paired",pair_version="A",sample_at=t,
                           oldest_flow_at=t,net_yi={"甲":net,"乙":5-i}))
    out=v3_flow.continuous(frames,NOW,trade_day=True)
    top=out["most_improved"][0]
    assert top["last_net_yi"]<0 and top["path"]["retained_pct"]==50
    assert top["path"]["surrendered_yi"]==2
    assert out["most_reduced"][0]["path"]["retained_pct"] is None
    assert v3_flow.trajectory([0,4,-1])["retained_pct"]==-25
    frames[1]["pair_version"]="changed"
    with pytest.raises(ValueError):
        v3_flow.continuous(frames,NOW,trade_day=True)


def test_flat_path_is_undefined_and_no_breakout_lookahead():
    df=bars(["20261223"],NOW)
    df.iloc[-1,df.columns.get_loc("high")]=14
    result=v3_series.movement(df)
    assert result["signed_efficiency"] is None and result["prior_high"]==12


def test_etf_sqlite_gap_stale_and_read_only(tmp_path):
    db=tmp_path/"macro.db"
    con=sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE metric_meta(code TEXT, freq TEXT,unit TEXT,lag_days INTEGER,enabled INTEGER);
    INSERT INTO metric_meta VALUES ('etf_share_chg','daily','亿份',1,1);
    CREATE TABLE macro_daily(code TEXT,trade_date TEXT,as_of TEXT,source TEXT,is_stale INTEGER,value REAL,ingested_at TEXT);
    INSERT INTO macro_daily VALUES ('etf_share_chg','20261221','20261218','tushare:fund_share',1,1,'2026-12-21 15:00:01');
    INSERT INTO macro_daily VALUES ('etf_share_chg','20261223','20261222','tushare:fund_share',0,0,'2026-12-23 09:01:01');
    """)
    con.close()
    days=["20261218","20261221","20261222","20261223"]
    before=db.read_bytes()
    result=v3_etf._basket(db,days,NOW)
    assert result["available"] and result["coverage"]==1/3 and result["sum_yi"] is None
    assert [r["delta_yi"] for r in result["history"]]==[None,None,0.]
    assert db.read_bytes()==before and list(tmp_path.iterdir())==[db]
    (tmp_path/"macro.db-wal").touch()
    with pytest.raises(ValueError):
        v3_etf._basket(db,days,NOW)


def test_etf_does_not_inflate_partial_coverage():
    code="510300.SH"
    dates=["20261221","20261222"]
    shares=pd.DataFrame(dict(ts_code=[code]*2,trade_date=dates,fd_share=[50000.,52000.]))
    shares.attrs.update(data_kind="MOCK",unit="万份")
    def run(index):
        return v3_etf.fund_linkage(code,dates,shares,1.,.75,{"a":.4,"b":.6},{"a":2.},
                                   effective=dates[-1], index=index)
    a=run("399300.SZ")
    assert a["share_change_yi"]==[.2] and a["price_minus_index_pp"]==.25
    assert a["covered_weight"]==.4 and a["observed_contribution_pp"]==.8
    with pytest.raises(ValueError):
        run("399006.SZ")
    shares.attrs["unit"]="份"
    with pytest.raises(ValueError):
        run("399300.SZ")
