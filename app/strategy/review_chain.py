"""Read-only, personal daily training. No current spot quotes or provider calls."""
from __future__ import annotations

import re
import time

import numpy as np
import pandas as pd

from app.strategy.daily_review import BAR, CODES, RANGE, _read_day, _setup_masks, _try
from app.strategy.tech_chain import _CHAINS, _to_ts
from mcp_server.closed_research import _require

LOOKBACK = 120
CONTEXT = 5


def _catalog(groups):
    """One security per code. Keep overlapping node membership for the drill-down only."""
    ids, names, chains = {}, [], []
    for chain in groups:
        layers = []
        for layer in chain['layers']:
            nodes = []
            for node in layer['nodes']:
                keys = []
                for name, short in node['leaders']:
                    code = _to_ts(short)
                    _require(bool(re.fullmatch(CODES, code)))
                    if code not in ids:
                        ids[code] = len(ids)
                        names.append(name)
                    if ids[code] not in keys:
                        keys.append(ids[code])
                if keys:
                    nodes.append(dict(name=node['name'], ids=keys))
            if nodes:
                layers.append(dict(name=layer['layer'], nodes=nodes))
        if layers:
            chains.append(dict(name=chain['name'], layers=layers))
    _require(0 < len(ids) <= 400)
    return list(ids), names, chains


def _event_rows(hit, reference, adjusted, low, adj, market):
    """Reserve T..T+5 in time order even if later data are missing. Never select on outcome."""
    events = []
    next_free = RANGE
    for t in np.flatnonzero(hit).tolist():
        if t < next_free or t + 5 >= len(hit):
            continue
        if not np.isfinite(reference[t]) or reference[t] <= 0:
            continue
        next_free = t + 6
        path = adjusted[t:t+6]
        lows = low[t+1:t+6]
        if not (np.isfinite(path).all() and np.isfinite(lows).all() and np.min(path)>0):
            events.append([t,None])
            continue
        scale = float(adj[t])
        guard = round(float(reference[t])/scale, 4)
        broken = next((i for i,v in enumerate(path[1:],1) if round(float(v)/scale,4)<guard),0)
        returns = [round(float((path[i]/path[0]-1)*100),2) for i in (1,3,5)]
        base = market[t+1:t+6]
        benchmark = (round(float((np.prod(1+base/100)-1)*100),2)
                     if np.isfinite(base).all() else None)
        events.append([t,*returns,broken,round(float((lows.min()/path[0]-1)*100),2),benchmark])
    return events


def _series(arrays, market, groups, start, codes, names, days):
    eligible, masks = _setup_masks(arrays, market)
    close = arrays['close']*arrays['adj']
    volumes = arrays['vol']
    ma5 = close.rolling(5).mean()
    prior = ma5.shift().to_numpy()
    fields = [
        arrays['pct_chg'], arrays['net'], arrays['close'],
        volumes/volumes.rolling(5).mean().shift(),
        ma5/arrays['adj'], close.rolling(20).mean()/arrays['adj'],
    ]
    # Values used for selection stay unrounded. Encode compact rows only for replay + warm-up.
    fields = [x.iloc[start:].round(6).to_numpy() for x in fields]
    valid = eligible.to_numpy()
    flags = [(mask.fillna(False).to_numpy() & valid, ref.to_numpy()) for mask,ref,_ in masks]
    bits = sum(hit.astype('uint8') << i for i,(hit,_) in enumerate(flags))
    market = market.to_numpy()
    scaled = close.to_numpy()
    scaled_low = (arrays['low']*arrays['adj']).to_numpy()
    net_known = arrays['net'].rolling(5).count().eq(5).to_numpy()
    factors = arrays['adj'].to_numpy()
    stocks = []
    for j, code in enumerate(codes):
        events = [_event_rows(hit[:,j],ref[:,j],scaled[:,j],scaled_low[:,j],factors[:,j],market)
                  for hit,ref in flags]
        rows = []
        for i,day in enumerate(days[start:]):
            if not np.isfinite(fields[0][i,j]):
                rows.append(None)
                continue
            metrics = [float(x[i,j]) if np.isfinite(x[i,j]) else None for x in fields]
            industry = groups.get(day, ('',{}))[1].get(code)
            # Compare unrounded prices on a common adjustment basis, even on ex-dates.
            now, guard = scaled[start+i,j], prior[start+i,j]
            holds = bool(now>=guard) if np.isfinite(now) and np.isfinite(guard) else None
            rows.append([*metrics, int(bits[start+i,j]) if valid[start+i,j] else None, industry,
                         bool(net_known[start+i,j]), holds])
        # Keep unavailable decision days separate from missing outcomes after a hit.
        unavailable = [i for i in range(RANGE,len(days)) if not valid[i,j]]
        no_net = [i for i in range(RANGE,len(days)) if valid[i,j] and not net_known[i,j]]
        stocks.append(dict(code=code[:6],name=names[j],rows=rows,events=events,
                           unavailable=unavailable,noNet=no_net))
    return stocks


def chain_book(archive, calendar, daily, groups, visible):
    """Use the existing read set, same calendar and limits. Additional days are not stored whole."""
    days = calendar[-LOOKBACK:]
    start = len(days)-len(visible)-CONTEXT
    _require(start>=RANGE and days[-len(visible):]==visible)
    codes, names, chains = _catalog(_CHAINS)
    subset, medians = {}, {}
    for day in reversed(days):
        if day in daily:
            x = daily[day]
        else:
            _require(time.monotonic()<archive.deadline)
            x = _try(_read_day, archive, day)
        if x is None:
            continue
        medians[day] = float(x.pct_chg.median())
        subset[day] = x.reindex(codes)
    _require(time.monotonic()<archive.deadline)
    arrays = {k:pd.DataFrame({d:x[k] for d,x in subset.items()}).reindex(index=codes,columns=days).T
              for k in [*BAR,'adj','pct_chg','net']}
    stocks = _series(arrays,pd.Series(medians).reindex(days),groups,start,codes,names,days)
    return dict(days=days,start=start,context=CONTEXT,warm=RANGE,chains=chains,stocks=stocks,
                missingDays=[d for d in days if d not in subset],
                missingFlow=[d for d in days if d not in subset or not subset[d].net.notna().any()])
