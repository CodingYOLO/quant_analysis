"""收盘讲盘。仅在原报告进程中投影已有日档，绝不订阅、补采、调用模型或读取个人名单。"""
from __future__ import annotations

from datetime import datetime, timedelta
import math
import re

import pandas as pd
import pyarrow.parquet as pq

from mcp_server.close_breadth import read_close
from mcp_server.factor_screen_preview import cached_session
from mcp_server.theme_contract import label
from mcp_server.v3_research import Archive, BAD, SHANGHAI, fixed_table, money


def _optional(fn, *args):
    try:
        return fn(*args)
    except BAD:
        return None


def _prices(a, day):
    df = fixed_table(a, "tushare_daily", day,
                     ["open", "pre_close", "close", "pct_chg", "amount"], 4000)
    df = df.set_index("ts_code").apply(pd.to_numeric, errors="coerce")
    if (not df.index.str.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)").all()
            or not df[["close", "pre_close"]].gt(0).all().all()
            or not df[["close", "pre_close", "pct_chg", "amount"]].abs().lt(math.inf).all().all()
            or df.pct_chg.le(-100).any() or df.amount.lt(0).any() or df.amount.sum() <= 0):
        raise ValueError("invalid close sample")
    df["gap"] = ((df.open / df.pre_close - 1)*100).where(df.open.gt(0) & df.open.lt(math.inf))
    return df


def _mapping(a):
    # Match stock_basic's SW override, with the same fallback to the original industry.
    def read(folder, key, fields):
        path = a.root / folder / (key + ".parquet")
        # Mappings may be written before the bell, including on a Monday in the prior year.
        earliest = a.now - timedelta(days=1 if key == a.day else a.now.weekday()+1)
        token = a.watch(path, earliest.strftime("%Y%m%d"), 4 << 20)
        when = datetime.fromtimestamp(token[3]/1e9, SHANGHAI)
        if when.strftime("%Y%m%d" if key == a.day else "%GW%V") != key:
            raise ValueError("misdated mapping")
        with pq.ParquetFile(path) as pf:
            if (not 1 <= pf.metadata.num_rows <= 15000 or pf.num_row_groups > 64
                    or sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) > 16 << 20):
                raise ValueError("mapping size")
            frame = pf.read(columns=["ts_code", *fields], use_threads=False).to_pandas().set_index("ts_code")
            if not frame.index.is_unique or frame.index.hasnans:
                raise ValueError("invalid mapping")
            return frame
    basic = read("tushare_stock_basic", a.day, ["name", "industry"])
    sw = _optional(read, "tushare_sw_industry_l3", a.now.strftime("%GW%V"), ["l2_name"])
    if sw is not None:
        basic["industry"] = sw.l2_name.reindex(basic.index).fillna(basic.industry)
    basic["industry"] = basic.industry.where(basic.industry.map(label))
    return basic, "当周申万二级，缺项用原行业" if sw is not None else "当日基础行业"


def _index(a, code):
    path = a.root / ("tushare_index_"+code) / (a.day+".parquet")
    a.watch(path, a.day)
    with pq.ParquetFile(path) as pf:
        if (not 1 <= pf.metadata.num_rows <= 500 or pf.num_row_groups > 32
                or sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) > 2 << 20):
            return None
        df = pf.read(columns=["trade_date","ts_code","pct_chg"], use_threads=False).to_pandas()
    if (not df.ts_code.eq(code).all() or df.trade_date.max() != a.day
            or not df.trade_date.is_unique or df.ts_code.isna().any()):
        return None
    pct = float(df.loc[df.trade_date == a.day, "pct_chg"].item())
    return round(pct, 2) if math.isfinite(pct) else None


def _tempo(a):
    """Read the existing three-minute board buckets. Don't infer flow from turnover."""
    from mcp_server.v3_research_contract import bucket_ok
    def curve(day):
        raw = a.load("market_vol_curve", day+".json", day, curve=True)
        token = a.versions[a.root/"market_vol_curve"/(day+".json")]
        recorded = datetime.fromtimestamp(token[3]/1e9, SHANGHAI)
        times = sorted(k for k in raw if bucket_ok(k))
        values = [raw[k] for k in times]
        if (not times or len(times)!=len(raw) or recorded.strftime("%Y%m%d")!=day
                or recorded.strftime("%H%M")<times[-1]
                or any(type(x) not in (float,int) or not 0<x<1e14 for x in values)
                or values!=sorted(values)):
            return {}
        return raw
    data = curve(a.day)
    prior = (_optional(curve, a.days[-2]) or {}) if len(a.days)>1 else {}
    samples = []
    for start,end in (("0957","1000"),("1124","1130"),("1427","1430")):
        t = max((k for k in data if start<=k<=end), default=None)
        if t:
            change = f"（较前一交易日同档 {data[t]/prior[t]-1:+.1%}）" if t in prior else ""
            samples.append(f"{t[:2]}:{t[2:]} 档 {data[t]/1e8:,.0f} 亿{change}")
    if len(samples)>=2:
        return "再看原看板的累计成交额，"+"，".join(samples)+"。三分钟档只看成交节奏，和日线样本分开。"


def _late(a, today):
    """Only archived prices. Never use the disputed intraday order/volume conversions."""
    folder = a.root / "tail_archive"
    tail = folder / f"tail_{a.day}.parquet"
    a.watch(tail, a.day, 8 << 20)
    a.watch(folder / f"board_{a.day}.json", a.day)
    with pq.ParquetFile(tail) as pf:
        if (not 1000 <= pf.metadata.num_rows <= 20000 or pf.num_row_groups > 128
                or sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) > 32 << 20):
            return None
        df = pf.read(columns=["ts_code","close","prev_close","base_at","tail_ret"],
                     use_threads=False).to_pandas().set_index("ts_code")
        if not df.index.is_unique:
            return None
    read_close(a.root, now=a.now)
    df = df.dropna(subset=["tail_ret"])
    at = df.base_at.unique().item()
    if not re.fullmatch(r"14:(?:2[5-9]|3[0-9]|4[0-5]):[0-5][0-9]", at):
        return None
    pair = today.join(df, how="inner", rsuffix="_web")
    ok = ((pair.close - pair.close_web).abs() < .0001) & ((pair.pre_close - pair.prev_close).abs() < .0001)
    pair = pair[ok & pair.tail_ret.gt(-100) & pair.tail_ret.lt(math.inf)]
    if len(pair) < 5:
        return None
    return at, pair.tail_ret


def _concept(a):
    from app.factors.theme_wide import _is_junk_concept
    from app.strategy.concept_flow import _broad_reason, _is_non_theme
    def groups(day):
        df = fixed_table(a, "ths_concept_flow", day, ["name","net_amount","pct_change","company_num"], 50)
        if not df.name.is_unique:
            raise ValueError
        return {(r.ts_code, r.name): (round(float(r.net_amount),2), round(float(r.pct_change),2))
                for r in df.itertuples() if label(r.name) and r.company_num >= 5 and
                not (_is_junk_concept(r.name) or _broad_reason(r.name) or _is_non_theme(r.name))
                and math.isfinite(r.net_amount) and math.isfinite(r.pct_change)}
    now = groups(a.day)
    if not now:
        return None
    key = max(now, key=lambda k: abs(now[k][0]))
    net, pct = now[key]
    old = (_optional(groups, a.days[-2]) or {}).get(key) if len(a.days)>1 else None
    previous = f"上个交易日同名同码为{old[0]:+.2f} 亿，" if old else ""
    return (f"换个角度看题材，同花顺 {len(now)} 个有效概念中，净额绝对值最大的是{key[1]}。"
            f"{previous}今天为{net:+.2f} 亿，板块涨跌 {pct:+.2f}%。概念有重叠，不能和行业大单加总。")


def _market(df, previous, indices):
    up, down = int(df.pct_chg.gt(0).sum()), int(df.pct_chg.lt(0).sum())
    opening = df.gap.dropna()
    detail = "、".join(f"{name}{pct:+.2f}%" for name,pct in indices.items()) or "指数收盘缺档"
    if any(p>0 for p in indices.values()) and down*2>len(df):
        title = "有指数收红，多数股票却在下跌"
    elif any(p<0 for p in indices.values()) and up*2>len(df):
        title = "有指数收跌，多数股票却收涨"
    elif up*2>len(df):
        title = "多数个股收涨，再看强势是否扩散"
    elif down*2>len(df):
        title = "多数个股收跌，领涨方向能否独立走强"
    else:
        title = "涨跌都没过半，先看分化"
    amount = df.amount.sum()/1e5
    change = f"，较前一交易日 {amount/(previous.amount.sum()/1e5)-1:+.1%}（各日有效样本）" if previous is not None else ""
    text = (f"**{title}。** {detail}。日线 {len(df):,} 只，{up:,} 涨、{down:,} 跌，"
            f"涨幅中位数 {df.pct_chg.median():+.2f}%。成交 {amount:,.0f} 亿{change}。")
    if len(opening):
        start = opening.gt(0).mean()
        end = df.loc[opening.index, 'pct_chg'].gt(0).mean()
        text += (f" 同一批 {len(opening):,} 只里，高开占 {start:.1%}，收涨占 {end:.1%}，"
                 f"上涨面变化 {(end-start)*100:+.1f} 个百分点。")
        if start <= .5 < end:
            text += "开盘还没有过半股票上涨，到收盘，涨势已经扩散到多数股票。"
        elif end <= .5 < start:
            text += "开盘时多数股票在昨收上方，收盘时这份优势已经消失。"
        elif start < end < .5:
            text += "盘面有所修复，但上涨仍是少数。"
        elif .5 < end < start:
            text += "收涨的股票仍占多数，参与面比开盘窄了。"
    return text


def _rotation(df, late, previous):
    """Compare industry medians at observable endpoints using identical members."""
    stocks = df.dropna(subset=["industry","gap"])
    groups = stocks.groupby("industry", observed=True)
    board = groups[["gap","pct_chg"]].median().round(2)
    size = groups.size()
    board = board[size >= 3]
    if board.empty:
        return ["行业有效样本不足，不排轮动顺序。"], None
    start, end = board.gap.idxmax(), board.pct_chg.idxmax()
    line = f"比较 {len(board)} 个行业相对昨收的涨跌幅中位数。开盘居前的{start}，从 {board.at[start,'gap']:+.2f}% 到收盘 {board.at[start,'pct_chg']:+.2f}%。"
    if end != start:
        line += f"收盘居前的{end}开盘为 {board.at[end,'gap']:+.2f}%，收盘 {board.at[end,'pct_chg']:+.2f}%。"
    else:
        line += "它在两个时点都排在前列。"
    if board.pct_chg.max() <= 0:
        line += "最强行业的中位数也没涨，只能看相对抗跌。"
    lines = [line]
    sector = groups.get_group(end)
    if previous is not None:
        common = stocks.join(previous.pct_chg.rename("previous"),how="inner")
        pairs = common.groupby("industry", observed=True)
        ranks = pairs[["previous","pct_chg"]].median().round(2)
        ranks = ranks[pairs.size()>=3]
        if end in ranks.index and len(ranks)>1:
            leader = ranks.previous.idxmax()
            positions = ranks.rank(ascending=False,method="min").astype(int)
            old_rank, new_rank = positions.at[end,"previous"], positions.at[end,"pct_chg"]
            if old_rank == new_rank == 1:
                role = "两天都在首位"
            elif new_rank < old_rank:
                role = "排名前移"
            else:
                role = "同股排名没有前移"
            lines.append(f"跟上个交易日比，按当日分类只留两天都有行情的股票，在 {len(ranks)} 个行业中，"
                         f"{end}从第 {positions.at[end,'previous']} 到第 {positions.at[end,'pct_chg']}，{role}。"
                         + (f"上次排在前面的{leader}今天第 {positions.at[leader,'pct_chg']}。" if leader!=end else ""))
    up = int(sector.pct_chg.gt(0).sum())
    market = df.loc[df.gap.notna(), "pct_chg"].gt(0).mean()
    spread = round(100 * (up / len(sector) - market), 1)
    contrast = (f"比市场{'高' if spread > 0 else '低'} {abs(spread):.1f} 个百分点"
                if spread else "和市场基本持平")
    lines.append(f"把{end}放回大盘看。有开盘和收盘价的股票里，市场收涨占 {market:.1%}，"
                 f"{end}收涨占 {up/len(sector):.1%}，{contrast}。"
                 + ("这种强势集中在局部，不能据此判断整个市场回暖。" if market <= .5 < up/len(sector) else ""))
    lead = sector.sort_values(["amount","pct_chg"], ascending=False).iloc[0]
    peers = sector.drop(index=lead.name)
    ratio = peers.pct_chg.gt(0).mean()
    name = lead["name"] if label(lead["name"]) else lead.name
    stock = (f"看{end}里成交额最大的 {name}（{lead.name}），收盘 {lead.pct_chg:+.2f}%，"
             f"成交 {lead.amount/1e5:.1f} 亿")
    if pd.notna(lead.net):
        stock += f"，大单净额估算 {lead.net:+.2f} 亿"
    stock += f"。行业 {up}/{len(sector)} 只收涨，去掉它后 {int(peers.pct_chg.gt(0).sum())}/{len(peers)} 只上涨。"
    if ratio>.5:
        stock += "上涨覆盖多数同行。" if lead.pct_chg>0 else "这只成交活跃的股票反而落后于多数同行。"
    else:
        stock += "其余股票上涨未过半，不能把代表股当作全行业。"
    if sector.net.notna().all():
        net = round(float(sector.net.sum()),2)
        rest = round(float(peers.net.sum()),2)
        stock += f" 全组大单净额 {net:+.2f} 亿，去掉它后 {rest:+.2f} 亿。"
        if net>0 and rest<=0:
            stock += "一只股票就改变了净额判断，资金支持集中。"
            if ratio > .5:
                stock += "涨的是一群股票，但去掉这只股，剩下的同伴合起来就没有净流入了。"
        elif net<0 and rest>0:
            stock += "全组净流出掩盖了其余股票合计净流入。"
        elif rest>0 and ratio>.5:
            stock += "即使拿掉成交额最大的股票，其余同行仍是多数收涨、大单合计净流入。"
    else:
        stock += f" 行业内只有 {sector.net.count()}/{len(sector)} 只可核对大单，暂不判断资金是否集中。"
    lines.append(stock)
    # One active counterexample keeps the group median from becoming a stock call.
    opposite = peers[peers.pct_chg * board.at[end,"pct_chg"] < 0]
    if not opposite.empty:
        other = opposite.sort_values("amount", ascending=False).iloc[0]
        other_name = other["name"] if label(other["name"]) else other.name
        lines.append(f"再找一只走反方向的股票。{end}涨跌幅中位数 {board.at[end,'pct_chg']:+.2f}%，"
                     f"同行里反向且成交额最大的 {other_name}（{other.name}）却收 {other.pct_chg:+.2f}%。"
                     "如果只看板块排名，就会漏掉这种分化。")
    if late is not None:
        at, returns = late
        paired = stocks.join(returns.rename("tail"), how="inner")
        by = paired.groupby("industry", observed=True)["tail"]
        counts = by.size()
        medians = by.median().round(2)[(counts>=3) & (counts>=.7*size.reindex(counts.index))]
        if len(medians) >= 2:
            top, bottom = medians.idxmax(), medians.idxmin()
            def move(k):
                return f"{k} {medians[k]:+.2f}%（匹配 {counts[k]}/{size[k]}）"
            closing = (f"从 {at} 到收盘，按尾段涨跌中位数，覆盖达七成的 {len(medians)} 个行业中，"
                       + (f"最强的是{move(top)}，最弱的是{move(bottom)}。" if medians[top]!=medians[bottom] else "各行业相同。"))
            if end in medians:
                if end not in (top,bottom):
                    closing += f"收盘居前的{move(end)}。"
                if medians[end] < 0:
                    closing += f"{end}虽然全天排名靠前，最后一段却在回落。"
                elif medians[end] > 0:
                    closing += f"{end}在最后一段也有上涨。"
            lines.append(closing + "这是价格变化，不能说明资金何时进出。")
            return lines, end
    lines.append("尾盘同价配对不足，无法核实最后一段谁走强。")
    return lines, end


def _funds(df, previous, prior_money):
    from app.strategy.flow_watch import _state
    n = df.net.count()
    if not n:
        return ["收盘大单数据未核实，只能判断价格强弱，不能判断资金方向。"]
    lines = [f"当天匹配 {n:,}/{len(df):,} 只，大单与超大单合计净额估算 {df.net.sum():+,.2f} 亿。"]
    matched = df.dropna(subset=["industry"]).copy()
    comparable = previous is not None and prior_money is not None
    if comparable:
        matched = matched[matched.index.isin(previous.index)].copy()
        matched["before"] = prior_money.reindex(matched.index)
    else:
        matched["before"] = float("nan")
    # A wholly unreported exchange is excluded on both sides. Do not silently drop
    # isolated holes within an industry to turn a partial total into a full one.
    bj = matched.index.str.endswith(".BJ")
    if bj.any() and (not matched.loc[bj,"net"].notna().any() or
                     (comparable and not matched.loc[bj,"before"].notna().any())):
        matched = matched[~bj]
        lines.append("北交所资金缺整段，行业比较只看沪深。")
    group = matched.groupby("industry", observed=True)
    board = group.agg(n=("net","size"), known=("net","count"), earlier=("before","count"),
                      now=("net","sum"), prior=("before","sum"), pct=("pct_chg","median"))
    board = board[(board.n>=3) & (board.n==board.known)].round(2)
    if board.empty:
        return lines+["没有资金完整且至少三只的行业。"]
    board.loc[board.earlier!=board.n, "prior"] = float("nan")
    leaders = [board.now.idxmax(), board.now.idxmin()]
    diverge = board[(board.now*board.pct)<0]
    if not diverge.empty:
        leaders.append(diverge.now.abs().idxmax())
    lines.append(f"在 {len(board)} 个资金齐全的行业里，先看净额最高和最低的方向"
                 + ("，再看股价和资金有没有背离。" if not diverge.empty else "。"))
    for name in dict.fromkeys(leaders):
        item = board.loc[name]
        before = round(float(item.prior),2) if pd.notna(item.prior) else None
        move = f"前一日 {before:+.2f} 亿，今日 {item['now']:+.2f} 亿，{_state(item['now'],before)}" if before is not None else f"今日 {item['now']:+.2f} 亿，前值未核齐"
        if item.pct>0 and item["now"]<0:
            meaning = "价格在涨，大单净额却为负，涨势缺少这项确认。"
        elif item.pct<0 and item["now"]>0:
            meaning = "大单净额为正，价格还没跟上。"
        elif item.pct>0 and item["now"]>0:
            meaning = "价格与大单方向一致。"
        elif item.pct<0 and item["now"]<0:
            meaning = "价格和大单同时偏弱。"
        else:
            meaning = "按显示精度，至少一项接近零。"
        lines.append(f"**{name}**（{int(item.n)} 只）{move}。涨幅中位数 {item.pct:+.2f}%。{meaning}")
    if comparable:
        lines.append("跨日对照按当日分类取两天共同股票。即使一边流出、一边流入，也无法确认是同一笔钱换了板块。")
    return lines


def build_story(cache, day, *, now=None):
    """Return a private Markdown section. No guessed dates, no historical fallback."""
    now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    if (now.strftime("%Y%m%d") != day or now.hour<15 or cached_session(cache,now)!=(True,day)):
        return ""
    morning = now.replace(hour=9, minute=0)
    prior = cached_session(cache,morning)[1]
    if not prior or prior>=day:
        prior = None
    a = Archive(cache,now,[prior,day] if prior else [day])
    today = _prices(a,day)
    previous = _optional(_prices,a,prior) if prior else None
    net = _optional(money,a,day)
    prior_money = _optional(money,a,prior) if previous is not None and net is not None else None
    today["net"] = net if net is not None else float("nan")
    info = _optional(_mapping,a)
    scope = "行业映射缺失"
    if info:
        basic,scope = info
        today = today.join(basic)
    else:
        today["industry"] = today["name"] = None
    indices = {}
    for code, name in (("000001.SH","上证"),("399001.SZ","深成指"),("399006.SZ","创业板指")):
        value = _optional(_index,a,code)
        if value is not None:
            indices[name] = value
    tempo = _optional(_tempo,a)
    late = _optional(_late,a,today)
    concept = _optional(_concept,a)
    rotation, lead = _rotation(today,late,previous)
    lines = [f"## 今日盘面故事 · {day[:4]}-{day[4:6]}-{day[6:]}",
             _market(today,previous,indices),
             *([tempo] if tempo else []),
             "### 从开盘看到收盘，谁走到了前面",
             *rotation,
             "### 再看资金，谁得到了印证",
             *_funds(today,previous,prior_money)]
    if concept:
        lines.append(concept)
    question = (f"如果今天{lead}里成交额最大的那只股票下个交易日不涨，板块还能走强吗？"
                "先写下预期。收盘再看其余股票是否过半上涨、大单合计是否为正。"
                "如果只剩一只股冲高，板块扩散就没有得到验证。"
                if lead else "下个交易日指数和多数股能否同向？同时核对上涨占比和涨跌幅中位数，不凭指数下结论。")
    lines += ["### 留给下个交易日的一道题", question,
              f"> 北京时间 {now:%H:%M} 核对 · 站内 TuShare 未复权日线、收盘大单估算，{scope}。"
              + (f"前一交易日 {prior}。" if previous is not None else "缺可比前收日表。")
              + ("尾段来自网站收盘归档，逐股来源未核。" if late is not None else "")
              + "只比较有记录的时点，不推断盘中资金路径或交易者身份。"]
    a.check()
    if cached_session(cache,now)!=(True,day) or (prior and cached_session(cache,morning)[1]!=prior):
        return ""
    return "\n\n".join(lines)
