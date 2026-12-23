"""V2 website candidate. Mounted only in the explicitly assembled release."""
from datetime import datetime
import math
from pathlib import Path
import threading
import time

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from mcp_server import batch_policy, closed_research, stock_study, v2_request as contract
from mcp_server.closed_research import _require, _version
from mcp_server.factor_screen_preview import cached_session
from mcp_server.p0_preview import SHANGHAI

POLICY = Path.home()/".config"/"astock-agent"/"mcp-v2.json"


def _now():
    return datetime.now(SHANGHAI)


def _turnover(cache, day, now):
    """Same stock universe/unit as market_volume._baseline, without provider or curve writes."""
    import pyarrow.parquet as pq
    from app.strategy.realtime_hub import _is_a_stock
    dates, files = stock_study._calendar(cache, day)
    _require(len(dates)>=6)
    days=[]
    for stamp in dates[-6:]:
        path=cache/"tushare_daily"/(stamp+".parquet")
        version=files[path]=_version(path,4<<20)
        modified=datetime.fromtimestamp(version[3]/1e9,SHANGHAI)
        _require(stamp+"150000"<=modified.strftime("%Y%m%d%H%M%S") and modified<=now)
        with pq.ParquetFile(path) as pf:
            _require(4000<=pf.metadata.num_rows<=10000 and sum(
                pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups))<=16<<20)
            table=pf.read(columns=["ts_code","trade_date","amount"],use_threads=False)
            _require(table.column_names==["ts_code","trade_date","amount"])
        codes=set()
        amounts=[]
        for row in table.to_pylist():
            code, value=row["ts_code"],row["amount"]
            _require(str(row["trade_date"])==stamp and type(code) is str and code not in codes
                     and len(code)==9 and code[:6].isdigit() and _is_a_stock(code)
                     and type(value) in (float,int) and math.isfinite(value) and value>=0)
            codes.add(code)
            if not code.endswith(".BJ"):
                amounts.append(value)
        _require(len(amounts)>=4000 and math.fsum(amounts)>0)
        days.append(dict(day=stamp,included=len(amounts),amount_yi=round(math.fsum(amounts)/100000,6)))
    # A truncated day may still exceed the absolute minimum. Reject large sample breaks.
    sizes=[item["included"] for item in days]
    _require(min(sizes)>=.95*max(sizes) and all(_version(p,4<<20)==s for p,s in files.items()))
    return {"days":days},modified.isoformat()


def _leaders(cache, day, now, mock):
    """Replay two consecutive closed sessions with the original V1 ranking function."""
    dates, versions=stock_study._calendar(cache,day)
    _require(len(dates)>=2)
    archived=[]
    for d in dates[-2:]:
        folder=cache/"tail_archive"
        for path,limit in ((folder/f"tail_{d}.parquet",8<<20),(folder/f"board_{d}.json",1<<20)):
            versions[path]=_version(path,limit)
        cutoff=min(now,datetime.strptime(d,"%Y%m%d").replace(
            hour=23,minute=59,second=59,microsecond=999999,tzinfo=SHANGHAI))
        item=closed_research.read_research(cache,{"close_industry"},now=cutoff,mock=mock)
        _require(item["required_day"]==d and item["data_kind"]==("MOCK" if mock else "REAL"))
        rows=item["rankings"]["industry_strength"]
        _require(len(rows)==5)
        archived.append(dict(day=d,sample=item["as_of"],leaders=rows))
    _require(all(_version(p,8<<20)==version for p,version in versions.items()))
    return dict(sessions=archived),archived[-1]["sample"]


def distribution(at, old, change):
    """Count the full matched population before truncation. Never export the table."""
    _require(change and len(old)==len(change)==len({r["industry"] for r in change}))
    counts = dict(improved=0, unchanged=0, deteriorated=0,
                  still_negative=0, ended_zero=0, positive_from_negative=0,
                  positive_from_zero=0, positive_from_positive=0)
    negative = []
    for r in change:
        name = r["industry"]
        start, end, delta = old[name], r["net_yi"], r["net_delta"]
        _require(r["n"]>=3 and all(math.isfinite(x) for x in (start,end,delta))
                 and round(end-start,2)==delta)
        if delta <= 0:
            counts["unchanged" if delta==0 else "deteriorated"] += 1
            continue
        counts["improved"] += 1
        if end < 0:
            counts["still_negative"] += 1
            negative.append(dict(industry=name, n=r["n"], start_yi=start, end_yi=end, delta_yi=delta))
        elif end == 0:
            counts["ended_zero"] += 1
        else:
            origin = "negative" if start<0 else "positive" if start>0 else "zero"
            counts["positive_from_"+origin] += 1
    example = min(negative,key=lambda row:(-row["delta_yi"],row["industry"]),default=None)
    return dict(base_at=at.isoformat(),pairs=sum(r["n"] for r in change),groups=len(change),
                counts=counts,counterexample=example)


def _tail(cache,day,now,mock):
    item = closed_research.read_research(cache,{"close_flow","close_industry"},
                                          now=now,mock=mock,summarize=distribution)
    _require(item["required_day"]==day and item["rotation"] is not None
             and item["data_kind"]==("MOCK" if mock else "REAL"))
    return dict(item["rotation"],as_of=item["as_of"]),item["as_of"]


def research(cache, kind, args, *, now, mock=False):
    required,_=contract.request(kind,args)
    _require(now.utcoffset() is not None and not cache.is_symlink())
    now=now.astimezone(SHANGHAI)
    opened,day=cached_session(cache,now)
    _require(type(opened) is bool and day)
    if kind=="scan":
        from mcp_server import v2_screen
        data=v2_screen.read(cache,now,day,contract.criteria(**args))
        generated=data.pop("generated_at")
    elif kind=="rotation":
        data,generated=_leaders(cache,day,now,mock)
    elif kind=="tail":
        data,generated=_tail(cache,day,now,mock)
    elif kind=="volume":
        data,generated=_turnover(cache,day,now)
    else:
        symbol=args["code"]
        parts=args["parts"]
        item=stock_study.study(cache,symbol,now=now,mock=mock,components=parts)
        _require(item["closed_through"]==day and item["symbol"]==symbol and
                 item["data_kind"]==("MOCK" if mock else "REAL_LOCAL_CACHE"))
        fields=dict(periods="tushare_daily",chips="tushare_cyq_perf_all",flows="tushare_moneyflow")
        stamps=item["file_modified_at"]
        generated=stamps["tushare_daily"]
        data=dict(symbol=symbol,parts={k:item[k] for k in parts},
                  modified_at={k:stamps[fields[k]] for k in parts if item[k]["available"]})
    _require(cached_session(cache,now)==(opened,day))
    return dict(kind=kind,required=sorted(required),source=contract.SOURCE,
                data_kind="MOCK" if mock else "REAL",live=False,today_open=opened,
                query_time=now.isoformat(),actual_day=day,required_day=day,generated_at=generated,
                trade_date=datetime.strptime(day,"%Y%m%d").date().isoformat(),result=data)


def install(router, read, active, cache_dir):
    # Inherit the site's configured Basic authentication, V1 slots and threadpool.
    slot=threading.BoundedSemaphore(1)
    last=0.0

    def permitted():
        return active() | batch_policy.read_scopes(contract.SCOPES,POLICY)

    def run(kind, args, required):
        nonlocal last
        if not slot.acquire(blocking=False):
            raise HTTPException(429,"Research busy")
        try:
            started=time.monotonic()
            if last and started-last<5:
                raise HTTPException(429,"Wait before next research request")
            if not required<=permitted():
                raise HTTPException(403,"Scope disabled")
            last=started
            cache=cache_dir()
            try:
                result=research(cache,kind,args,now=_now())
            except (AttributeError,IndexError,ArithmeticError,ImportError) as exc:
                raise ValueError("Unusable research cache") from exc
            if (time.monotonic()-started>4 or cached_session(cache,_now())!=
                    (result["today_open"],result["required_day"])):
                raise HTTPException(503,"Session changed or read budget exceeded")
            return result
        finally:
            slot.release()

    @router.get("/v2/{kind}")
    async def v2(kind: str, request: Request):
        if kind not in ("scan","study","volume","tail","rotation"):
            raise HTTPException(404,"Not Found")
        params=request.query_params
        if len(request.scope["query_string"])>2048:
            raise HTTPException(422,"Request too long")
        multi={"scan":{"keys","filters"},"study":{"parts"},"volume":set(),"tail":set(),"rotation":set()}[kind]
        single={"scan":{"industry","preset"},"study":{"code"},"volume":set(),"tail":set(),"rotation":set()}[kind]
        if set(params)-multi-single or any(len(params.getlist(k))>1 for k in single):
            raise HTTPException(422,"Unexpected parameter")
        args={k:params.getlist(k) for k in multi}
        args.update({k:params.get(k,"") for k in single})
        try:
            required,_=contract.request(kind,args)
        except (TypeError,ValueError,KeyError):
            raise HTTPException(422,"Invalid selection") from None
        if not required<=permitted():
            raise HTTPException(403,"Scope disabled")
        result=await read(run,kind,args,required)
        if not required<=permitted():
            raise HTTPException(403,"Scope changed")
        return JSONResponse(result,headers={"Cache-Control":"private, no-store"})
