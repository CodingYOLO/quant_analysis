"""Synthetic, cache-only single-stock analysis. No live access."""
from datetime import timedelta
import json
import os

import pandas as pd
import pytest

from mcp_server import stock_study as s
from tests.test_mcp_research_delivery import daily_files, STAMP, partition
from tests.test_mcp_p1_local import mock_daily


CODE = "600001.SH"


def write(root,folder,day,row):
    path = root/folder/(day+".parquet")
    path.parent.mkdir(exist_ok=True)
    data = pd.DataFrame([dict(ts_code=CODE,trade_date=day,**row)] * 4000)
    data["ts_code"] = [CODE] + [f"60{i:04d}.SH" for i in range(2,len(data)+1)]
    data.to_parquet(path)
    os.utime(path,(STAMP.timestamp()-5,)*2)
    return path


def test_components_are_independent_and_zero_winner_rate_is_real(daily_files):
    cache, paths = daily_files
    day = paths[-1].stem
    chips = dict(cost_15pct=35,cost_50pct=44,cost_85pct=57,weight_avg=45,winner_rate=0)
    write(cache,"tushare_cyq_perf_all",day,chips)
    first = s.study(cache,CODE,now=STAMP,mock=True)
    assert first["data_kind"] == "MOCK" and not first["live"] and first["chips"]["winner"] == 0
    assert first["chips"]["position"] == "above" and not first["flows"]["available"]
    assert first["periods"]["sessions"] == 65 and first["periods"]["comparison"] == "insufficient"
    assert first["periods"]["periods"]["D"]["indicators"]["ma"]["ma20"] == 57.5
    assert "PRIVATE" not in json.dumps(first)
    write(cache,"tushare_cyq_perf_all",day,dict(chips,cost_50pct=99))
    assert not s.study(cache,CODE,now=STAMP,mock=True)["chips"]["available"]
    for symbol in ("510300.SH","../../foo","600001.SH,600002.SH"):
        with pytest.raises(ValueError):
            s.study(cache,symbol,now=STAMP,mock=True)


def test_flow_units_consecutive_window_and_replacement(daily_files):
    root,paths=daily_files
    row = {f"{side}_{size}_{measure}":100 for side in ("buy","sell")
           for size in ("lg","elg") for measure in ("amount","vol")}
    for i,p in enumerate(paths[-20:]):
        write(root,"tushare_moneyflow",p.stem,dict(row,buy_lg_amount=10100 if i>=15 else 100))
    result = s.study(root,CODE,now=STAMP,mock=True)
    assert result["flows"]["windows"]["5"]["net_yi"] == 5
    assert result["flows"]["windows"]["20"]["positive_days"] == 5
    assert result["flows"]["prior_five_net_yi"] == 0
    write(root,"tushare_moneyflow",paths[-3].stem,dict(row,sell_lg_amount=float("nan")))
    assert not s.study(root,CODE,now=STAMP,mock=True)["flows"]["available"]
    reader = s._Partitions(root,CODE,STAMP)
    reader.one("tushare_daily",paths[-1].stem,("close",))
    old = paths[-1].stat()
    paths[-1].write_bytes(paths[-1].read_bytes())
    os.utime(paths[-1],ns=(old.st_atime_ns,old.st_mtime_ns))
    with pytest.raises(ValueError):
        reader.check()


def test_three_periods_exclude_unfinished_periods_and_internal_gaps():
    frame = mock_daily(530)
    rows = {r["trade_date"]:r for r in frame.to_dict("records")}
    dates = list(rows)
    class Input:
        code = CODE
        def daily_suffix(self, days):
            for day in reversed(days):
                if day not in rows:
                    return
                yield rows[day]
    data = s._periods(Input(),dates,True)
    assert data["comparison"] == "aligned" and data["data_kind"] == "MOCK"
    for freq in "DWM":
        item=data["periods"][freq]
        assert item["direction"] == "up" and item["as_of"] <= dates[-1]
        assert item["indicators"]["ma"]["ma20"] > 0
    del rows[dates[-41]]
    short=s._periods(Input(),dates,True)
    assert short["sessions"] == 40 and short["comparison"] == "insufficient"


def test_trading_calendar_overlap_and_prior_day_must_be_consistent(daily_files):
    cache,paths=daily_files
    end=STAMP.date()-timedelta(days=365)
    start=end-timedelta(days=530)
    dates=pd.date_range(start,end)
    df=pd.DataFrame(dict(cal_date=dates.strftime("%Y%m%d"),is_open=(dates.weekday < 5).astype(int)))
    path=cache/"tushare_trade_cal"/f"{start:%Y%m%d}_{end:%Y%m%d}.parquet"
    df.to_parquet(path)
    assert len(s._calendar(cache,paths[-1].stem)[0])==530
    df.loc[df.index[-1],"is_open"]=1-df.is_open.iloc[-1]
    df.to_parquet(path)
    with pytest.raises(ValueError):
        s.study(cache,CODE,now=STAMP,mock=True)


def test_sector_missing_rank_does_not_mean_zero(partition,monkeypatch):
    root, _, _, df = partition
    original=s.read_research
    monkeypatch.setattr(s,"read_research",lambda *a,**k:original(*a,**k,mock=True))
    result=s._sector(root,df.ts_code.iloc[0],STAMP,"20261221")
    assert result["top_five_rank"]==1 and result["tail_change_yi"]==500
    monkeypatch.setattr(s,"read_research",lambda *a,**k:dict(rankings={"industry_strength":[]},
        required_day="20261221",as_of=STAMP.isoformat()))
    out=s._sector(root,df.ts_code.iloc[0],STAMP,"20261221")
    assert out["top_five_rank"] is None and out["tail_change_yi"] is None


@pytest.mark.parametrize("bad", ["duplicate", "wrong_day", "future", "before_close"])
def test_projected_daily_rows_must_match_file_and_clock(daily_files, bad):
    cache, paths = daily_files
    path = paths[-3]
    frame = pd.read_parquet(path)
    if bad == "duplicate":
        frame = pd.concat([frame, frame], ignore_index=True)
    if bad == "wrong_day":
        frame["trade_date"] = paths[-4].stem
    frame.to_parquet(path)
    written = STAMP.timestamp()-30
    if bad == "future":
        written = STAMP.timestamp()+30
    if bad == "before_close":
        written = s.datetime.strptime(path.stem,"%Y%m%d").replace(tzinfo=s.SHANGHAI,hour=14).timestamp()
    os.utime(path,(written,)*2)
    study = s.study(cache,CODE,now=STAMP,mock=True)
    assert not study["periods"]["available"]


def test_daily_gap_never_bridges_to_previous_chunk(daily_files):
    cache, paths = daily_files
    paths[-25].rename(cache/"absent.parquet")
    item = s.study(cache,CODE,now=STAMP,mock=True)["periods"]
    assert item["sessions"] == 24 and item["continuous_suffix_only"]
    assert item["comparison"] == "insufficient"
