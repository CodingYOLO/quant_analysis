"""Website-only study of a single security. Never fetch, write or populate a cache."""
from datetime import datetime, timedelta
import math
import time

from mcp_server.closed_research import _require, _version, read_research
from mcp_server.factor_screen_preview import cached_session
from mcp_server.p0_preview import SHANGHAI, CODE


def _calendar(cache, end):
    """Stitch only complete, overlapping calendar windows already used by v45."""
    import pyarrow.parquet as pq

    stamp = datetime.strptime(end, "%Y%m%d")
    first = stamp - timedelta(days=530)
    dates, files = {}, {}
    for shift in [0, *range(365, 377)]:
        last = stamp - timedelta(days=shift)
        start = first - timedelta(days=shift)
        path = cache/"tushare_trade_cal"/f"{start:%Y%m%d}_{last:%Y%m%d}.parquet"
        if shift and not path.exists():
            continue
        files[path] = _version(path, 2 << 20)
        with pq.ParquetFile(path) as pf:
            _require(pf.metadata.num_rows == 531)
            table = pf.read(columns=["cal_date","is_open"],use_threads=False)
        data = {str(row["cal_date"]):row["is_open"] for row in table.to_pylist()}
        for i in range(531):
            day = (start + timedelta(days=i)).strftime("%Y%m%d")
            _require(data.get(day) in (0,1) and dates.get(day,data[day]) == data[day])
            dates[day] = data[day]
        if shift:
            break
    _require(dates[end] == 1)
    return sorted(k for k,v in dates.items() if v)[-530:], files


class _Partitions:
    """Bounded, single-symbol, projected reads with final replacement checks."""
    def __init__(self, cache, code, now):
        self.cache, self.code, self.now = cache, code, now
        self.paths = {}
        self.bytes = 0
        self.deadline = time.monotonic()+3.6

    def identify(self, folder, day):
        _require(time.monotonic() < self.deadline and len(self.paths) < 560)
        path = self.cache/folder/(day+".parquet")
        version = _version(path, 4 << 20)
        _require(self.paths.get(path,version)==version)
        self.bytes += version[2]
        date = datetime.fromtimestamp(version[3]/1e9, SHANGHAI)
        _require(self.bytes <= 192<<20 and date <= self.now and
                 date.strftime("%Y%m%d%H%M%S") >= day+"150000")
        self.paths[path] = version
        return path

    def daily_suffix(self, dates):
        """Filter in Arrow. Check each filename and date before joining any rows."""
        import pyarrow.dataset as ds

        fields = ("open","high","low","close","vol")
        days = dates[::-1]
        for i in range(0,len(days),24):
            paths = {}
            for day in days[i:i+24]:
                try:
                    paths[day] = str(self.identify("tushare_daily",day))
                except (OSError,ValueError):
                    break
            if not paths:
                return
            dataset = ds.dataset(list(paths.values()),format="parquet")
            for frag in dataset.get_fragments():
                meta = frag.metadata
                _require(0 < meta.num_rows <= 10000 and
                         sum(meta.row_group(j).total_byte_size for j in range(meta.num_row_groups)) <= 16<<20)
            selected = dataset.scanner(
                columns=["__filename","trade_date",*fields],
                filter=ds.field("ts_code")==self.code, batch_size=10000,
                batch_readahead=1, fragment_readahead=1, use_threads=False)
            results = {}
            for batch in selected.to_batches():
                _require(batch.num_rows <= 1)
                for row in batch.to_pylist():
                    day = str(row["trade_date"])
                    _require(day in paths and row.pop("__filename")==paths[day] and day not in results)
                    _require(all(type(row[k]) in (int,float) and math.isfinite(row[k]) for k in fields))
                    results[day] = row
            for day in days[i:i+24]:
                if day not in results:
                    return
                yield results[day]

    def one(self, folder, day, keys, *, minimum=1):
        import pyarrow.parquet as pq
        import pyarrow.compute as pc

        path = self.identify(folder,day)
        with pq.ParquetFile(path) as pf:
            _require(minimum <= pf.metadata.num_rows <= 10000)
            _require(sum(pf.metadata.row_group(i).total_byte_size
                         for i in range(pf.num_row_groups)) <= 16<<20)
            data = pf.read(columns=["ts_code","trade_date",*keys],use_threads=False)
        _require(len(data.column_names) == 2+len(keys))
        selected = data.filter(pc.equal(data["ts_code"],self.code))
        _require(len(selected) == 1)
        row = selected.to_pylist()[0]
        _require(str(row["trade_date"]) == day)
        for key in keys:
            _require(type(row[key]) in (int,float) and math.isfinite(row[key]))
        return row

    def check(self):
        _require(all(_version(path,4<<20) == ver for path,ver in self.paths.items()))


def _chips(reader, day, close):
    from app.strategy.chip_cost import _cyq_latest
    import pandas as pd

    keys = ("cost_15pct","cost_50pct","cost_85pct","weight_avg","winner_rate")
    row = reader.one("tushare_cyq_perf_all",day,keys,minimum=4000)
    _require(0 < row["cost_15pct"] <= row["cost_50pct"] <= row["cost_85pct"] and
             row["weight_avg"] > 0 and 0 <= row["winner_rate"] <= 100)

    class Cached:
        def get_cyq_perf(self, code, start, end):
            _require(code == reader.code and day == end)
            return pd.DataFrame([row])

    item = _cyq_latest(reader.code, day, Cached())
    _require(item and item["date"] == day)
    # The web display helper formats a true zero winner rate as None.
    item["winner"] = row["winner_rate"]
    return dict(available=True, **item, median=row["cost_50pct"],
                source="Tushare cyq_perf",price_unit="CNY/share",
                price_vs_avg_pct=round(100*(close/item["avg"]-1),4),
                position="below" if close < item["p15"] else "above" if close > item["p85"] else "inside",
                note="全体筹码的估算成本，单位元。获利盘单位为百分比。不能据此识别机构持仓。")


def _flows(reader, days):
    from app.strategy.chip_cost import _main_frame
    import pandas as pd

    keys = [f"{side}_{size}_{measure}" for side in ("buy","sell")
            for size in ("lg","elg") for measure in ("amount","vol")]
    _require(len(days) == 20)
    rows = [reader.one("tushare_moneyflow", day, keys,minimum=4000) for day in days]
    _require(all(r[k] >= 0 for r in rows for k in keys))
    frame = _main_frame(pd.DataFrame(rows))
    series = frame["namt"].to_list()
    _require(all(math.isfinite(v) for v in series))
    by_period = {}
    for length in (1,5,20):
        part = series[-length:]
        by_period[str(length)] = dict(start=days[-length], end=days[-1],
                                      net_yi=round(math.fsum(part)/10000,6),
                                      positive_days=sum(v>0 for v in part))
    return dict(available=True, windows=by_period,source="Tushare moneyflow",
                prior_five_net_yi=round(math.fsum(series[-10:-5])/10000,6),
                note="日频大单加超大单净额，单位亿元。与盘中内外盘推算的主动净额口径不同。")


def _next_open(cache, day, files):
    """Only a complete continuation of a known calendar can certify a short week."""
    import pyarrow.parquet as pq

    stamp = datetime.strptime(day,"%Y%m%d")
    folder = cache/"tushare_trade_cal"
    path = folder/f"{stamp-timedelta(days=15):%Y%m%d}_{stamp+timedelta(days=15):%Y%m%d}.parquet"
    if not path.exists():
        return None
    files[path]=_version(path,2<<20)
    with pq.ParquetFile(path) as pf:
        _require(0 < pf.metadata.num_rows <= 31)
        rows=pf.read(columns=["cal_date","is_open"],use_threads=False).to_pylist()
    calendar = {str(r["cal_date"]):r["is_open"] for r in rows}
    _require(len(calendar)==len(rows) and calendar.get(day)==1)
    for offset in range(1,16):
        key = (stamp+timedelta(days=offset)).strftime("%Y%m%d")
        if key not in calendar:
            return None
        _require(calendar[key] in (0,1))
        if calendar[key]:
            return key
    return None


def _periods(reader, dates, mock, next_session=None):
    from app.strategy.mcp_p1_local import (
        compare_closed_trends, indicator_snapshot, FREQUENCIES, _closed_periods,
    )
    import pandas as pd

    # Never bridge missing sessions. The continuous suffix may still support D or W.
    rows = list(reader.daily_suffix(dates))
    _require(len(rows)>=22)
    frame = pd.DataFrame(rows[::-1])
    frame.attrs["data_kind"] = "MOCK" if mock else "REAL_LOCAL_CACHE"
    args = dict(adjustment="none",closed_through=dates[-1],next_session=next_session)
    result = compare_closed_trends(reader.code,"stock",frame,None,**args)
    _require(result["available"])
    for frequency, item in result["periods"].items():
        if not item["closed_bars"]:
            continue
        bars, _ = _closed_periods(frame,FREQUENCIES[frequency],dates[-1],next_session)
        _require(len(bars)==item["closed_bars"] and item["as_of"]==bars.iloc[-1].trade_date)
        # Labels can fall on a non-trading day. Publish actual last included sessions.
        def trading_day(label):
            return next(d for d in reversed(dates[-len(frame):]) if d<=label)
        item["period_label"]=item["as_of"]
        item["as_of"]=trading_day(item["period_label"])
        if len(bars)>=5:
            item["indicators"]=indicator_snapshot(bars)
        if len(bars)>=10:
            prior=bars.iloc[:-1]
            item["previous_at"]=trading_day(prior.iloc[-1].trade_date)
            item["previous"]=indicator_snapshot(prior)
    result.update(sessions=len(rows),start=dates[-len(rows)],continuous_suffix_only=len(rows)<len(dates),
                  source="Tushare daily",price_unit="CNY/share",
                  note="仅连续完整收盘数据，不复权。周月排除首残段及未确认结束的末段。周期末标签可能为休市日。")
    return result


def _sector(cache, code, now, day):
    import pyarrow.parquet as pq
    import pyarrow.compute as pc

    path=cache/"tail_archive"/f"tail_{day}.parquet"
    before=_version(path,8<<20)
    with pq.ParquetFile(path) as pf:
        _require(0<pf.metadata.num_rows<=20000)
        tbl=pf.read(columns=["ts_code","industry","trade_date"],use_threads=False)
        row=tbl.filter(pc.equal(tbl["ts_code"],code))
    _require(len(row)==1 and str(row["trade_date"][0].as_py())==day)
    name=row["industry"][0].as_py()
    _require(type(name) is str and 0<len(name)<=40)
    data=read_research(cache,{"close_industry","close_flow"},now=now)
    _require(data["required_day"]==day and _version(path,8<<20)==before)
    ranks=data["rankings"]["industry_strength"]
    position=next((i for i,g in enumerate(ranks,1) if g["industry"]==name),None)
    change=data.get("rotation") or {}
    delta=next((r["delta_yi"] for k in ("increases","decreases")
                for r in change.get(k,[]) if r["industry"]==name),None)
    return dict(available=True,industry=name,top_five_rank=position,tail_change_yi=delta,
                source="Website tail archive",
                as_of=data["as_of"],base_at=change.get("base_at"),
                note="仅对照同日榜单，未入榜或无证据时为空。尾盘双时点估算差不代表持续净流入。")


def study(cache, code, *, now, mock=False, components=None):
    """No public route. Single code, independent components, one calendar cutoff."""
    from app.strategy.realtime_hub import _is_a_stock
    _require(now.utcoffset() is not None and code.isascii() and CODE.fullmatch(code) and _is_a_stock(code))
    _require(not cache.is_symlink())
    now=now.astimezone(SHANGHAI)
    opened,day=cached_session(cache,now)
    _require(type(opened) is bool and day)
    dates,files=_calendar(cache,day)
    reader=_Partitions(cache,code,now)
    price=reader.one("tushare_daily",day,("close",))["close"]
    _require(price>0)
    result=dict(symbol=code,closed_through=day,query_time=now.isoformat(timespec="seconds"),
                source="Website Tushare closed partitions and site tail archive",
                data_kind="MOCK" if mock else "REAL_LOCAL_CACHE", live=False)
    parts={"chips":lambda:_chips(reader,day,price), "flows":lambda:_flows(reader,dates[-20:]),
           "periods":lambda:_periods(reader,dates,mock,_next_open(cache,day,files))}
    if not mock:
        parts["industry"]=lambda:_sector(cache,code,now,day)
    selected = set(parts) if components is None else set(components)
    _require(selected and selected <= set(parts))
    for key,part in parts.items():
        if key not in selected:
            continue
        try:
            result[key]=part()
        except (TypeError,KeyError,OSError,ValueError,OverflowError,RuntimeError,ZeroDivisionError):
            result[key]=dict(available=False,reason="缺少同日完整分区或数据校验未通过")
    reader.check()
    result["file_modified_at"] = {
        p.parent.name:datetime.fromtimestamp(sig[3]/1e9,SHANGHAI).isoformat(timespec="seconds")
        for p,sig in reader.paths.items() if p.stem == day}
    _require(all(_version(path,2<<20)==v for path,v in files.items()))
    _require(cached_session(cache,now)==(opened,day))
    return result
