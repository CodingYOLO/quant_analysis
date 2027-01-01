"""Historical study from the existing site cache only. No provider, account or live hub."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
import re
import time

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from app.data.moneyflow import MAIN_FLOW_COLS, main_net_wan
from app.factors.core import volume_ratio
from app.strategy import perception_trainer as trainer
from app.strategy.sector_metrics import _breadth_panels
from app.strategy.sector_diagnosis import CONFIG
from app.strategy.sw_membership import members_asof, JUNK_L2
from mcp_server.closed_research import _require, _version
from mcp_server.v3_research import Archive, BAD, SHANGHAI, fixed_table
from mcp_server.v3_history import wider_calendar

WINDOW = 25
WARM = 25
CODES = r'(?:(?:60[0-9]|68[89])\d{3}\.SH|(?:00[0-3]|30[0-2])\d{3}\.SZ)'
INDICES = {'000001.SH':'上证', '399001.SZ':'深成指', '399006.SZ':'创业板', '000688.SH':'科创50'}
BAR = ['open','high','low','close','vol']
TOPICS = ['缩量回踩','放量突破','价格与资金背离','逆势抗跌','高位冲高回落','缠论结构']
# Descriptive screens. No success probabilities or executable trading rules.
MIN_SECTOR = 5
RANGE = 20


def _try(fn, *args):
    try:
        return fn(*args)
    except BAD:
        return None


def _optional_table(a, path, cols, limit):
    _require(not path.parent.is_symlink() and (path in a.versions or len(a.versions) < 1300))
    version = _version(path, 4 << 20)
    _require(datetime.fromtimestamp(version[3]/1e9, SHANGHAI) <= a.now)
    _require(a.versions.get(path, version) == version)
    if path not in a.versions:
        _require(a.bytes+version[2] < 480 << 20)
        a.versions[path] = version
        a.bytes += version[2]
    with pq.ParquetFile(path) as pf:
        md = pf.metadata
        _require(set(cols).issubset(pf.schema_arrow.names)
                 and 1 <= md.num_rows <= limit and md.num_row_groups <= 64
                 and sum(md.row_group(i).total_byte_size for i in range(md.num_row_groups)) < 16 << 20)
        return pf.read(columns=cols, use_threads=False).to_pandas()


def _files(a, folder, key):
    directory = a.root / folder
    if directory.is_symlink() or not directory.is_dir():
        return []
    paths = []
    for i, path in enumerate(directory.iterdir()):
        _require(i < 12000)
        if path.suffix == '.parquet' and re.fullmatch(key, path.stem):
            paths.append(path)
    return sorted(paths, reverse=True)


def _index_series(a, code, days):
    """A cached range can contain later dates. Use only dated, unique selected rows."""
    rows = {}
    span = _files(a, 'tushare_index_range', re.escape(code)+r'_\d{8}_\d{8}')
    daily = _files(a, 'tushare_index_'+code, r'\d{8}')
    files = [p for p in span if p.stem[-8:] >= days[0] and p.stem[-17:-9] <= days[-1]]
    files += [p for p in daily if p.stem >= days[0]]
    for path in sorted(files, key=lambda f:f.stem[-8:], reverse=True)[:32]:
        frame = _try(_optional_table, a, path, ['ts_code','trade_date','pct_chg'], 6000)
        if frame is None or not frame.ts_code.eq(code).all() or not frame.trade_date.is_unique:
            continue
        for d, v in zip(frame.trade_date, pd.to_numeric(frame.pct_chg, errors='coerce')):
            if d in days and pd.notna(v) and abs(v) < 100:
                rows.setdefault(d, round(float(v), 3))
        if len(rows) == len(days):
            break
    return rows


def _unique_members(members):
    # Match the site's L2 universe before checking ambiguous constituents.
    buckets = defaultdict(set)
    for name, codes in members.items():
        if not name or name in JUNK_L2 or name=='<NA>':
            continue
        for c in codes:
            if isinstance(c,str) and re.fullmatch(CODES,c):
                buckets[c].add(name)
    mapping = {c:next(iter(names)) for c,names in buckets.items() if len(names)==1}
    return mapping, set(buckets).difference(mapping)


def _maps(a, days):
    hist = _files(a, 'tushare_sw_member_hist', r'\d{4}W\d{2}')
    basics = _files(a, 'tushare_stock_basic', r'\d{8}')
    stock_names, groups = {}, {}
    history = None
    if hist:
        history = _try(_optional_table, a, hist[0], ['ts_code','l2_name','in_date','out_date'], 65000)
    for d in days:
        prior = next((p for p in basics if p.stem <= d), None)
        if prior and prior not in stock_names:
            table = _try(_optional_table, a, prior, ['ts_code','name'], 12000)
            stock_names[prior] = (table.set_index('ts_code').name.dropna().to_dict()
                                  if table is not None and table.ts_code.is_unique else {})
        stock_names[d] = stock_names.get(prior, {})
        week = datetime.strptime(d,'%Y%m%d').strftime('%GW%V')
        if history is not None and week <= hist[0].stem:
            members = _try(members_asof, history, d)
            if not members:
                continue
            source = '成分历史重建'
        else:
            path = a.root / 'tushare_sw_industry_l3' / (week+'.parquet')
            sw = _try(_optional_table, a, path, ['ts_code','l2_name'], 12000)
            if sw is None:
                continue
            when = datetime.fromtimestamp(a.versions[path][3]/1e9, SHANGHAI)
            if when.strftime('%GW%V') != week or when.strftime('%Y%m%d') > d:
                continue
            members = {k:list(v.ts_code.unique()) for k,v in sw.groupby('l2_name') if k not in JUNK_L2}
            source = '周快照 '+week
        mapping, ambiguous = _unique_members(members)
        if mapping:
            groups[d] = (source, mapping, ambiguous)
    return stock_names, groups


def _read_day(a, d):
    raw = fixed_table(a,'tushare_daily',d,[*BAR,'amount','pre_close','pct_chg'],4000)
    x = raw.set_index('ts_code')
    x = x.loc[x.index.str.fullmatch(CODES)].drop(columns='trade_date').apply(pd.to_numeric,errors='coerce')
    ok = (np.isfinite(x).all(axis=1) & x.low.gt(0) & x.pre_close.gt(0) & x.vol.gt(0)
          & x.amount.gt(0) & x.low.le(x[['open','close']].min(axis=1))
          & x.high.ge(x[['open','close']].max(axis=1))
          & (((x.close/x.pre_close-1)*100-x.pct_chg).abs() < .05))
    x = x[ok].copy()
    _require(len(x) >= 4000)
    adj = _try(fixed_table, a, 'tushare_adj_factor', d, ['adj_factor'], 4000)
    if adj is not None:
        f = pd.to_numeric(adj.set_index('ts_code').adj_factor, errors='coerce')
        x['adj'] = f.where(f.between(1e-10,1e10))
    else:
        x['adj'] = np.nan
    mf = _try(fixed_table, a, 'tushare_moneyflow', d, MAIN_FLOW_COLS, 4000)
    x['net'] = np.nan
    if mf is not None:
        cols = list(MAIN_FLOW_COLS)
        v = mf[cols].apply(pd.to_numeric, errors='coerce')
        x['net'] = main_net_wan(mf.loc[(np.isfinite(v)&v.ge(0)).all(axis=1)])/10000
    return x


def _day_summary(d, frame, index, previous):
    pct = frame.pct_chg
    amount = float(frame.amount.sum()) / 1e5
    avg = np.mean(previous) if len(previous)==5 and None not in previous else None
    return dict(day=d,n=len(frame),up=int(pct.gt(0).sum()),down=int(pct.lt(0).sum()),
                amount=round(amount,1),vs5=round(float((amount/avg-1)*100),2) if avg else None,
                mid=round(float(pct.median()),3),indices={k:v[d] for k,v in index.items() if d in v},
                sectors=[], mapped=0, flowN=int(frame.net.count()))


def _sector_rows(frame, names, mapping, on_ma5, on_ma20):
    # Pct and participation use all traded members. Missing flows never become zero.
    table = frame[['pct_chg','net']].copy()
    table['sector'] = table.index.map(mapping)
    table['up'] = table.pct_chg.gt(0)
    table['ma5'],table['ma20'] = on_ma5,on_ma20
    table = table.dropna(subset=['sector']).sort_index()
    g = table.groupby('sector')
    stats = g.agg(n=('up','size'), up=('up','sum'), mid=('pct_chg','median'),
                  avg=('pct_chg','mean'), net=('net','sum'), nf=('net','count'),
                  ma5=('ma5','mean'), ma20=('ma20','mean'), n5=('ma5','count'), n20=('ma20','count'))
    high, low = g.pct_chg.idxmax(), g.pct_chg.idxmin()
    def stock(c):
        return dict(code=c[:6], name=str(names.get(c,c[:6])), pct=round(float(table.at[c,'pct_chg']),3))
    rows = []
    for r in stats[stats.n >= MIN_SECTOR].itertuples():
        top = stock(high[r.Index])
        rows.append(dict(name=r.Index, n=r.n, up=r.up, mid=round(r.mid,3),
                         net=round(r.net,4) if r.nf == r.n else None, nf=r.nf,
                         ma5=round(100*r.ma5,1) if r.n5 else None,
                         ma20=round(100*r.ma20,1) if r.n20 else None, n20=r.n20, n5=r.n5,
                         top=top, lag=stock(low[r.Index]),
                         rest=round((r.avg*r.n-top['pct'])/(r.n-1),3)))
    return sorted(rows, key=lambda s:(-s['mid'],-s['up']/s['n'],s['name']))


def flow_state(v, prev):
    if v is None or prev is None:
        return '缺对照'
    if v == 0:
        return '净额为零'
    if prev == 0:
        return '零转流入' if v > 0 else '零转流出'
    if v > 0:
        if prev < 0:
            return '由负转正'
        return '流入扩大' if v > prev else '流入收窄' if v < prev else '流入持平'
    if prev > 0:
        return '由正转负'
    return '流出收窄' if v > prev else '流出扩大' if v < prev else '流出持平'


def phase(rows):
    """Rolling, descriptive evidence only. Transition needs five consecutive observations."""
    if len(rows)!=5 or any(not r or r['net'] is None for r in rows):
        return '待核','缺连续五日可比记录'
    prev, last = rows[-2:]
    net = [r['net'] for r in rows]
    move = [r['mid'] for r in rows]
    broad = [r['up']/r['n'] for r in rows]
    if min(r['n'] for r in rows) < .8*max(r['n'] for r in rows):
        return '待核','样本规模变化超过两成'
    if last['mid'] < 0 and broad[-1] < .4 and all(v<0 for v in net[-2:]):
        return '退潮','连续两日净流出，今日上涨不足四成'
    if last['mid'] > 0 and (net[-1]<0 or broad[-1]<broad[-2]-.15):
        return '分歧','中位数涨，净流出或上涨面下降超15个百分点'
    if (last['mid']>CONFIG['ret5_up'] and broad[-1]>=.8 and net[-1]>0
            and sum(v>0 for v in move)>=3):
        return '高潮','五天至少三天上涨，今日八成以上上涨且中位涨幅超2%'
    if (min(net[-3:])>0 and sum(v>0 for v in move)>=4 and broad[-1]>=.6
            and last['ma5'] is not None and last['n5']>=.8*last['n'] and last['ma5']>=CONFIG['ma5_high']):
        return '主升','三日净流入，五天至少四天上涨，短均线广度较高'
    if net[-1]>0 and last['mid']>0 and broad[-1]>=.6 and broad[-1]-broad[-2]>=.15:
        return '扩散','净流入且上涨面扩张至少15个百分点，当前达到六成'
    if prev['net']<=0<net[-1] and move[-1]>0 and broad[-1]>.5:
        return '启动','净额转正且过半上涨'
    if min(net[-2:])>0 and abs(sum(move))<CONFIG['ret5_flat'] and sum(net)>0:
        return '潜伏','连续两日净流入，五日中位涨幅之和绝对值小于2%'
    return '观察','方向尚不集中'


def annotate(frames):
    track = defaultdict(list)
    for i,day in enumerate(frames):
        for rank,r in enumerate(day['sectors'],1):
            hist = track[r['name']]
            if hist and (hist[-1][0]!=i-1 or frames[i-1]['mapping']!=day['mapping']):
                hist.clear()
            hist.append((i,r))
            seq = [x[1] for x in hist[-5:]]
            nets = [x['net'] for x in seq]
            sizes = [x['n'] for x in seq]
            pair = len(seq)>1 and min(sizes[-2:]) >= .8*max(sizes[-2:])
            full = len(nets)==5 and None not in nets and min(sizes) >= .8*max(sizes)
            r.update(rank=rank, phase=phase(seq), state=flow_state(r['net'],nets[-2] if pair else None),
                     net5=round(sum(nets),4) if full else None,
                     priorRank=seq[-2]['rank'] if pair else None)
            r['inDays'] = sum(x>0 for x in nets) if r['net5'] is not None else None
            r['streak'] = 0
            for x in reversed(nets if full else []):
                if x is None or x<=0:
                    break
                r['streak'] += 1


def _case(topic, days, pos, raw, code, name, sector, support, note):
    """Select on the prefix. Anchor every price to the decision day, including later lows."""
    history = raw.loc[days[0 if topic==5 else pos-RANGE]:days[pos]]
    _require(len(history)>=RANGE+1 and history[BAR+['adj']].notna().all().all())
    anchor = float(history.adj.iloc[-1])
    def bars(rows):
        scaled = rows[BAR[:-1]].mul(rows.adj/anchor, axis=0)
        return [[day,*map(float,v),float(rows.at[day,'vol'])] for day,v in zip(rows.index,scaled.values)]
    past = bars(history)
    today = past[-1][4]
    guard = float(support)/anchor
    vr = volume_ratio(history.vol)
    data = dict(topic=topic, day=days[pos], code=code[:6], name=name, sector=sector,
                guard=round(guard,4), vol=round(vr,3), note=note, bars=past,
                net=round(float(history.net.iloc[-1]),4) if pd.notna(history.net.iloc[-1]) else None)
    target = days[pos+1:pos+6]
    forward = raw.reindex(target)
    if len(target)!=5 or forward[BAR+['adj']].isna().any().any():
        return data, None
    later = bars(forward)
    returns = [round((v[4]/today-1)*100,2) for v in later]
    outcome = dict(bars=later, returns=returns,
                   adverse=round((min(v[3] for v in later)/today-1)*100,2),
                   touch=next((j for j,v in enumerate(later,1) if round(v[3],4)<data['guard']),None),
                   broken=next((j for j,v in enumerate(later,1) if round(v[4],4)<data['guard']),None),
                   bucket=trainer.bucket_of(returns[-1]))
    outcome['grades'] = {b['key']:trainer.score(b['key'],outcome['bucket']) for b in trainer.buckets_meta()}
    return data, outcome


def _profile(q, code, market):
    """Twenty changes known by the decision close. Never inspect the answer."""
    from app.strategy.stock_profile import _metrics
    bars = pd.DataFrame(q['bars'][-21:],columns=['day',*BAR]).set_index('day')
    _require(len(bars)==21 and bars.index[-1]==q['day'] and bars.index.is_unique)
    bars['pct_chg'] = bars.close.pct_change(fill_method=None)*100
    stats = _metrics(bars,code,q['name'])
    ret = bars.pct_chg.iloc[1:]
    context = market.reindex(ret.index)
    def excess(mask):
        diff = (ret - context)[mask].dropna()
        return dict(n=len(diff), mean=round(float(diff.mean()),2) if len(diff)>=5 else None,
                    beat=int((diff>0).sum()))
    return dict(amplitude=stats['amplitude_avg'], drawdown=stats['max_drawdown'],
                rising=excess(context>0), falling=excess(context<0),
                distance=round((bars.close.iloc[-1]/q['guard']-1)*100,2) if q['guard']>0 else None)


def _past_setups(raw, mask, reference, day):
    """Mature, non-overlapping earlier examples for the same code and setup."""
    prefix = raw.loc[:day]
    index = prefix.index
    selected = mask.reindex(index).fillna(False)
    values = prefix.close*prefix.adj
    returns, held = [],0
    i = RANGE
    while i+5<len(prefix):
        t = index[i]
        path = values.iloc[i:i+6]
        floor = reference.get(t)
        if (selected.at[t] and pd.notna(floor) and floor>0 and path.notna().all()
                and values.iloc[i-RANGE:i].notna().all()):
            returns.append(float((path.iloc[-1]/path.iloc[0]-1)*100))
            held += int(path.iloc[1:].min()>=floor)
            i += 6
        else:
            i += 1
    return dict(n=len(returns), held=held, up=sum(x>0 for x in returns),
                median=round(float(np.median(returns)),2) if len(returns)>=3 else None)


def _setup_masks(arrays, med):
    """Shared backward-looking definitions for blind examples and event comparisons."""
    prices = {k:arrays[k]*arrays['adj'] for k in BAR[:-1]}
    c,v = prices['close'],arrays['vol']
    ma5,ma20 = c.rolling(5).mean().shift(), c.rolling(20).mean().shift()
    top = prices['high'].rolling(20).max().shift()
    ratio = v / v.rolling(5).mean().shift()
    eligible = c.rolling(RANGE+1).count().eq(RANGE+1)
    masks = [
        ((prices['low']<=ma5)&(c>=ma5)&(c.shift()>=ma5)&(ma5>ma20)&(ratio<.7),
         ma5, '触及后收回前五日均线，成交量低于此前五日均量的七成'),
        ((c>top)&(ratio>1.5),top,'收盘突破此前20日最高价，成交量超过此前五日均量的1.5倍'),
        ((c>c.shift(5))&(arrays['net'].rolling(5).sum()<0)&(c>ma20), ma20,
         '五日价格上涨，大单估算合计净流出，收盘仍在前20日均线上方'),
        ((arrays['pct_chg']>0).mul(med<0,axis=0)&(c>ma20), ma20,
         '沪深样本中位数下跌，个股收涨并站上前20日均线'),
        ((prices['high']>=top)&(c<top)&(c<prices['open'])&(c>ma20),ma20,
         '盘中触及或超过此前20日高点，收阴并回到前高下方'),
    ]
    return eligible, masks


def _drills(days, data, names, groups, now):
    """Candidate masks use exactly the current and previous sessions. One liquid example per setup."""
    from app.strategy.desk_chan import daily_study
    valid = {d:x for d,x in data.items() if x is not None}
    arrays = {k:pd.DataFrame({d:x[k] for d,x in valid.items()}).reindex(columns=days).T
              for k in [*BAR,'adj','amount','pct_chg','net']}
    med = arrays['pct_chg'].median(axis=1)
    eligible, masks = _setup_masks(arrays, med)
    items = []
    for i in range(WARM,len(days)-5):
        d = days[i]
        if d not in valid:
            continue
        picked = set()
        mapping = groups.get(d, ('',{}))[1]
        def sample(code, topic, ref, note, chan=False):
            raw = pd.DataFrame({k:a[code] for k,a in arrays.items()})
            if chan:
                h = raw.loc[:d].reset_index(names='trade_date').assign(ts_code=code)
                if h[BAR+['adj']].isna().any().any():
                    return False
                factors = h[['trade_date','ts_code','adj']].rename(columns={'adj':'adj_factor'})
                study = _try(lambda:daily_study(h, factors, list(h.trade_date),as_of=now))
                zones = study['stroke']['zones'] if study else []
                if not zones:
                    return False
                z = zones[-1]
                if h.close.iloc[-1] < z.floor:
                    return False
                note = f'日线笔级最近中枢 {z.floor:.2f}–{z.ceiling:.2f}，观察价格与中枢的位置'
                signals = study['stroke']['signals']
                if signals:
                    latest = signals[-1]
                    note += ' · 最近确认的候选结构为' + latest.label + '，不等同交易信号'
                ref = z.floor*h.adj.iloc[-1]
            q, ans = _case(topic,days,i,raw,code,str(names[d].get(code,code[:6])),
                           mapping.get(code),ref,note)
            q['profile'] = _try(_profile,q,code,med)
            if not chan:
                mask,reference,_ = masks[topic]
                q['similar'] = _try(_past_setups,raw,mask[code],reference[code],d)
            items.append(dict(q=q,answer=ans))
            picked.add(code)
            return True
        order = arrays['amount'].loc[d,eligible.loc[d]].sort_index().sort_values(ascending=False,kind='stable')
        for topic,(mask,reference,note) in enumerate(masks):
            choices = order.index[mask.loc[d,order.index].fillna(False)]
            code = next((x for x in choices if x not in picked),None)
            if code:
                sample(code,topic,reference.at[d,code],note)
        for code in order.index[:5]:
            if code not in picked and sample(code,5,None,'',True):
                break
    return items


def build(root: Path, end: str, now: datetime, *, chains=False):
    """No date guessing or live fallback. All input files are rechecked at the end."""
    _require(now.tzinfo is not None and not root.is_symlink() and re.fullmatch(r'\d{8}',end))
    now = now.astimezone(SHANGHAI)
    stop = datetime.strptime(end,'%Y%m%d').replace(tzinfo=SHANGHAI,hour=15,minute=2)
    _require(stop<=now)
    a = Archive(root,now,[end])
    calendar = wider_calendar(a,a.versions)
    days = calendar[-WINDOW-WARM:]
    _require(len(days)==WINDOW+WARM and days[-1]==end)
    daily = {d:_try(_read_day,a,d) for d in days}
    _require(daily[end] is not None and time.monotonic() < a.deadline)
    names,groups = _maps(a,days[WARM-5:])
    indexes = {k:_index_series(a,c,days[WARM-5:]) for c,k in INDICES.items()}
    extra = {}
    if chains:
        from app.strategy.review_chain import chain_book
        extra['chainBook'] = chain_book(a, calendar, daily, groups, days[-WINDOW:])
    panel = pd.DataFrame({d:x.close*x.adj for d,x in daily.items() if x is not None}).reindex(columns=days)
    above,mask = _breadth_panels(panel,(5,20))
    amounts,frames = [],[]
    for d in days[WARM-5:]:
        x = daily[d]
        if x is None:
            frames.append(dict(day=d,n=0,sectors=[],mapping=None))
            amounts.append(None)
            continue
        frame = _day_summary(d,x,indexes,amounts[-5:])
        amounts.append(float(x.amount.sum())/1e5)
        source, mapping, ambiguous = groups.get(d,(None,{},set()))
        frame.update(mapping=source,mapped=int(x.index.isin(mapping).sum()),
                     conflicts=int(x.index.isin(ambiguous).sum()) if mapping else None)
        if mapping:
            series = [above[w][d].astype(float).where(mask[w][d]) for w in (5,20)]
            frame['sectors'] = _sector_rows(x,names[d],mapping,*series)
        frames.append(frame)
    annotate(frames)
    items = _drills(days,daily,names,groups,now)
    stamp = a.check()
    # Only the small aggregate prefix needed by the first chart. Never include future sessions.
    prefix = [dict(day=f['day'],mapping=f['mapping'],sectors=[
        {k:r[k] for k in ('name','mid','net','n','up','phase')} for r in f['sectors']
    ]) for f in frames[:-WINDOW]]
    return dict(frames=frames[-WINDOW:],prefix=prefix,drills=items,topics=TOPICS,buckets=trainer.buckets_meta(),
                generated=now.strftime('%Y-%m-%d %H:%M'), updated=stamp[:16].replace('T',' '),
                missing=sum(not f['n'] for f in frames[-WINDOW:]), **extra)
