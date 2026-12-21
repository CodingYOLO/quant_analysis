"""Website-only daily study. Read the existing v45 calendar and daily partitions."""
from datetime import datetime, timedelta
import time

from mcp_server.closed_research import _require, _version
from mcp_server.factor_screen_preview import cached_session
from mcp_server.p0_preview import SHANGHAI


def read_daily(cache, code, scopes, *, now, mock=False):
    import pandas as pd
    import pyarrow.parquet as pq
    import pyarrow.compute as pc
    from app.data.history_loader import load_price_matrix
    from app.strategy.mcp_p1_local import build_local_kline
    from app.strategy.realtime_hub import _is_a_stock
    from mcp_server.p0_preview import CODE
    from mcp_server.freshness import observation

    _require(now.utcoffset() is not None and code.isascii() and CODE.fullmatch(code)
             and _is_a_stock(code) and scopes and scopes <= {"daily_bars","daily_indicators"})
    now = now.astimezone(SHANGHAI)
    opened, day = cached_session(cache, now)
    _require(type(opened) is bool and day)
    end = datetime.strptime(day,"%Y%m%d")
    before = {}
    started = time.monotonic()
    expected = []
    cap = 2 << 20

    class CacheOnly:
        def get_trade_cal(self, start_date, end_date):
            # v45 uses 265 sessions with a 530-day calendar. No directory walk.
            start = (end - timedelta(days=530)).strftime("%Y%m%d")
            path = cache / "tushare_trade_cal" / f"{start}_{day}.parquet"
            before[path] = _version(path,cap)
            with pq.ParquetFile(path) as pf:
                _require(pf.metadata.num_rows <= 531)
                cal = pf.read(columns=["cal_date","is_open"], use_threads=False).to_pandas()
            cal["cal_date"] = cal.cal_date.astype(str)
            cal = cal[cal.cal_date.between(start_date,end_date)].sort_values("cal_date")
            _require(cal.cal_date.tolist() == pd.date_range(start_date,end_date).strftime("%Y%m%d").tolist()
                     and cal.is_open.isin([0,1]).all())
            expected.extend(cal.loc[cal.is_open == 1,"cal_date"].tolist()[-65:])
            _require(len(expected) == 65 and expected[-1] == day)
            return cal

        def get_daily(self, trade_date):
            _require(trade_date in expected and time.monotonic()-started < 2)
            path = cache / "tushare_daily" / f"{trade_date}.parquet"
            version = before[path] = _version(path,cap)
            modified = datetime.fromtimestamp(version[3]/1e9,SHANGHAI)
            _require(trade_date+"150000" <= modified.strftime("%Y%m%d%H%M%S") and modified <= now
                     and sum(v[2] for v in before.values()) <= (48 << 20))
            with pq.ParquetFile(path) as pf:
                _require(0 < pf.metadata.num_rows <= 10000)
                table = pf.read(columns=["ts_code","trade_date","open","high","low","close","vol"],
                                use_threads=False)
                _require(len(table.column_names) == 7)
                selected = table.filter(pc.equal(table["ts_code"], code))
            _require(len(selected) == 1 and str(selected["trade_date"][0].as_py()) == trade_date)
            return selected.to_pandas()

    series = load_price_matrix(day, CacheOnly(), n_days=65)
    frame = pd.DataFrame({k:m[code] for k,m in zip(("close","open","high","low","vol"),series,strict=True)})
    _require(frame.index.tolist() == expected and len(before) == 66)
    frame["trade_date"] = frame.index
    frame.attrs["data_kind"] = "MOCK" if mock else "REAL_LOCAL_CACHE"
    result = build_local_kline(code,"stock",frame.reset_index(drop=True),None,frequency="D",
                               adjustment="none",closed_through=day,output_bars=10)
    _require(result["available"] and all(_version(p,cap) == v for p,v in before.items())
             and cached_session(cache,now) == (opened,day))
    for category in scopes:
        _require(observation("daily" if category == "daily_bars" else "indicators", now=now,
                             required_day=day, actual_day=result["source_daily_last_date"])["usable"])
    out = dict(data_kind="MOCK" if mock else "REAL", source="Web Tushare closed daily cache",
               scopes=sorted(scopes), code=code, frequency="D", adjustment="none", live=False,
               trade_date=end.date().isoformat(), required_day=day, today_open=opened, sessions=len(frame),
               query_time=now.isoformat(timespec="seconds"),
               generated_at=datetime.fromtimestamp(before[cache/"tushare_daily"/f"{day}.parquet"][3]/1e9,
                                                   SHANGHAI).isoformat(timespec="seconds"))
    if "daily_bars" in scopes:
        out["bars"] = [{k:r[k] for k in ("period_end","open","high","low","close")} for r in result["bars"]]
    if "daily_indicators" in scopes:
        out["indicators"] = result["indicators"]
    return out
