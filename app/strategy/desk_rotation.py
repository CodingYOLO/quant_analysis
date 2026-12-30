"""Offline contract for a future verified V3.4 window. No data access or enable path.

Consume the existing zero-origin sector projection only. In particular a ranking
of daily cumulative estimates, two endpoint snapshots or a changing cohort is
not an input. This module is intentionally not imported from the live board.
"""
from datetime import datetime

from app.strategy.theme_focus import finite
from mcp_server.p0_preview import SHANGHAI
from mcp_server.v3_series import trajectory
from mcp_server.v3_signal_contract import flow_state

PACE = {"crossed_positive":"后段速度转正", "crossed_negative":"后段速度转负",
        "inflow_growing":"净流入加快", "inflow_fading":"净流入放缓",
        "outflow_narrowed":"净流出放缓", "outflow_growing":"净流出加快",
        "steady_in":"净流入速度持平", "steady_out":"净流出速度持平",
        "flat_or_zero":"存在零速区间"}


def summarize(ts, sector, minutes, *, as_of, units_verified=False, cohort_verified=False):
    """Missing evidence always suppresses the estimate, including the direction."""
    if units_verified is not True or cohort_verified is not True:
        return None
    if (minutes not in (5,15,30) or not isinstance(ts,(list,tuple)) or not 3<=len(ts)<=64
            or not all(finite(t) and 0<t<4102444800 for t in ts)
            or not finite(as_of) or not 0<=as_of-ts[-1]<=15
            or not minutes*60<=ts[-1]-ts[0]<=minutes*60+50
            or any(not 0<b-a<=50 for a,b in zip(ts,ts[1:]))):
        return None
    first,last=(datetime.fromtimestamp(t,SHANGHAI) for t in (ts[0],ts[-1]))
    a,b=(x.strftime("%H%M") for x in (first,last))
    if first.date()!=last.date() or not ("0930"<=a<=b<"1130" or "1300"<=a<=b<"1457"):
        return None
    if not isinstance(sector,dict):
        return None
    line,price=sector.get("active_yi"),sector.get("mean_pct")
    n,mapped=sector.get("paired"),sector.get("mapped")
    if (type(n) is not int or type(mapped) is not int or n<5 or not n<=mapped or n<.7*mapped
            or not all(isinstance(x,(list,tuple)) and len(x)==len(ts) and all(finite(v) for v in x)
                       for x in (line,price)) or line[0]!=0):
        return None
    trend=flow_state(ts,price,line,window=True)
    return dict(start=ts[0],end=ts[-1],paired=n,mapped=mapped,estimate=True,
                net="窗口净流入" if line[-1]>0 else "窗口净流出" if line[-1]<0 else "窗口持平",
                pace=PACE[trend["state"]],change=trend,path=trajectory(line),
                price_change_pp=round(price[-1]-price[0],4))
