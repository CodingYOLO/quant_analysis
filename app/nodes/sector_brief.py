"""Read-only sector reminders for the two existing evening editions."""
from __future__ import annotations

from collections import Counter
from contextlib import closing
from datetime import datetime
import json
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
from statistics import median

from mcp_server import v3_series
from mcp_server.closed_research import _version
from mcp_server.factor_screen_preview import cached_session
from mcp_server.theme_contract import label
from mcp_server.v3_research import Archive, BAD, SHANGHAI, _read_map, diagnosis, fixed_table, money

log = logging.getLogger(__name__)
KINDS = {"industry": "行业", "concept": "概念"}
MIN_GROUP = 5
MIN_COVER = .9


def _number(v, low=-1e8, high=1e8):
    return type(v) in (float, int) and math.isfinite(v) and low <= v <= high


def _stamp(path):
    # No SQLite initialization, journal creation or reading through an active WAL.
    for suffix in ("-wal", "-journal"):
        side = Path(str(path) + suffix)
        if os.path.lexists(side) and (side.is_symlink() or side.stat().st_size):
            raise ValueError("unsettled theme archive")
    return _version(path, 512 << 20)


def _inserted(record, day, now):
    # Upserts preserve created_at. It is NOT a quote time or last update.
    stamp = datetime.strptime(record["created_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI)
    return day + "150000" <= stamp.strftime("%Y%m%d%H%M%S") <= day + "235959" and stamp <= now


def _rows(db, table, fields, day, now):
    sql = f"""SELECT theme_type,theme_name,created_at,{fields} FROM {table}
              WHERE trade_date=? AND theme_type IN ('industry','concept') LIMIT 3001"""
    data = db.execute(sql, (day,)).fetchall()
    if len(data) > 3000:
        raise ValueError("oversize theme snapshot")
    out, seen = {}, set()
    for row in data:
        key = row["theme_type"], row["theme_name"]
        if key in seen:
            out.pop(key, None)
            continue
        seen.add(key)
        try:
            if label(key[1]) and _inserted(row, day, now):
                out[key] = dict(row)
        except (TypeError, ValueError):
            continue
    return out


def _themes(root, day, prior, now):
    path = root / "theme_heat.db"
    token = _stamp(path)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro&immutable=1", uri=True,
                                 timeout=.2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        heat = _rows(db, "theme_heat_all_in_one",
                     "heat_score, money_flow_1d, sample_count, breadth_ma20", day, now)
        previous = _rows(db, "theme_heat_all_in_one", "heat_score", prior, now) if prior else {}
        try:
            opinions = _rows(db, "theme_llm", """score_llm,
                CASE WHEN length(news_evidence)<=8192 THEN news_evidence END AS heads,
                CASE WHEN length(web_sources)<=32768 THEN web_sources END AS sources""", day, now)
        except (sqlite3.Error, ValueError):
            opinions = {}
    if token != _stamp(path):
        raise ValueError("changed theme archive")
    return heat, previous, opinions, token


def _headline(row, day):
    """Never display model prose as news. Require a matching dated publisher title."""
    try:
        heads, sources = json.loads(row["heads"]), json.loads(row["sources"])
    except (ValueError, TypeError, RecursionError):
        return ""
    if type(heads) is not list or type(sources) is not list:
        return ""
    for x in sources:
        if not isinstance(x, dict) or x.get("date") != day:
            continue
        title, site = x.get("title"), x.get("site")
        if (type(title) is str and title in heads and label(site) and 4 <= len(title) <= 76
                and not re.search(r"[a-zA-Z0-9]\.[a-zA-Z]", site)
                and re.fullmatch(r"[\w\u4e00-\u9fff ，。；：、！？%（）《》“”·,.+—\-]{4,76}", title)
                and not re.search(r"[a-zA-Z0-9]\.[a-zA-Z]", title)):
            return f"{site}《{title}》"
    return ""


def _industry(a):
    from app.nodes.rotation_story import _mapping
    base, _ = _mapping(a)
    return {name: set(group.index) for name, group in base.groupby("industry", observed=True)}


def _samples(a, names):
    # Exactly the narrow mapping used by build_concept_wide. No wide/THS net fallback.
    groups = {}
    try:
        groups.update({("industry", k): v for k, v in _industry(a).items()})
    except BAD:
        pass
    try:
        found, *_ = _read_map(a, "ths_concept_members", names, None, 450000)
        groups.update({("concept", k): v for k, v in found.items()})
    except BAD:
        pass
    return groups


def _measure(row, members, prices, flows):
    # Always compare identical members, including across an ISO week boundary.
    if (not members or len(members) < MIN_GROUP or not _number(row["money_flow_1d"])
            or not _number(row["sample_count"], MIN_GROUP, 2_100_000)
            or row["sample_count"] < len(members)):
        return None
    current = flows[-1]
    covered = members.intersection(current)
    today = math.fsum(current[c] for c in covered)
    if abs(today - row["money_flow_1d"]) > .005001:
        return None
    for n in (5, 3, 2, 1):
        if len(flows) < n:
            continue
        shared = members.intersection(prices, *flows[-n:])
        if len(shared) >= max(MIN_GROUP, MIN_COVER * len(members)):
            nets = [math.fsum(m[c] for c in shared) for m in flows[-n:]]
            pcts = [prices[c] for c in shared]
            return dict(n=len(shared), total=len(members), nets=nets, mid=median(pcts),
                        up=sum(p > 0 for p in pcts))
    return None


def _condition(x):
    net, mid = x["nets"][-1], x["mid"]
    majority = 2*x["up"] > x["n"]
    if majority and net < 0:
        return "上涨却净流出", "若净额仍负且收涨家数降到一半以下，警惕强势松动。"
    if mid > 0 and not majority:
        return "上涨面未过半", "中位涨幅为正，但收涨未过半。先看参与面能否扩大。"
    if mid <= 0 and net > 0:
        return "净流入但涨幅中位数未转正", "等上涨面过半且净额保持正值，转负则承接假设失效。"
    if majority and net > 0:
        if len(x["nets"]) == 5 and sum(x["nets"]) < 0:
            return "单日修复", "五日净额仍负。观察资金能否延续，不能认定持续回流。"
        return "涨势有资金配合", "复核上涨面能否继续过半，净额转负要下调判断。"
    if net < 0:
        return "资金仍弱", "先看净额能否转正，再看板块内多数股票能否收涨。"
    return "方向未明", "尚缺价格和资金的共同确认。"


def _change(nets):
    today = nets[-1]
    if len(nets) > 1:
        before = nets[-2]
        if before < 0 < today:
            return "由负转正"
        if before > 0 > today:
            return "由正转负"
        if before < today < 0:
            return "流出收窄，仍为负"
        if today < before < 0:
            return "净流出扩大"
        if today > before > 0:
            return "净流入扩大"
        if before > today > 0:
            return "净流入减弱"
    return "净流入" if today > 0 else "净流出" if today < 0 else "净额为零"


def _amount(v):
    if 0 < abs(v) < .005:
        return "微正" if v > 0 else "微负"
    return f"{v:+.2f}" if v else "0"


def _card(key, row, sample, prior, model, day, rank):
    kind, name = key
    old, ai = prior.get("heat_score"), model.get("score_llm")
    change = f"，较前一交易日 {row['heat_score']-old:+.1f} 分" if _number(old, 0, 100) else ""
    view = f"AI 研判 {ai:g} 分" if _number(ai, 0, 100) else "AI 未评分"
    title, watch = _condition(sample)
    nets = sample["nets"]
    flow = (" → ".join(_amount(v) for v in nets[-2:]) + " 亿" if len(nets)>1
            else "今日 "+_amount(nets[-1])+" 亿")
    trail = f"三日合计 {_amount(math.fsum(nets[-3:]))} 亿，" if len(nets) >= 3 else ""
    trail += (f"五日合计 {_amount(math.fsum(nets))} 亿，五日中 {sum(v>0 for v in nets)} 天为正。"
              if len(nets)==5 else "五日同股窗口不足。")
    ma = row["breadth_ma20"]
    breadth = (f"站上 MA20 的比例 {ma:g}%。"
               if _number(ma,0,100) and sample["total"] == row["sample_count"] else "均线广度待核。")
    participation = sample["up"]/sample["n"]
    margin = 100 * (participation - sample["market"])
    lines = [f"### {KINDS[kind]} · {name}　{title}",
             f"量化热度 {row['heat_score']:g} 分（第 {rank} 名{change}），{view}。{breadth}",
             f"同股样本 {sample['n']}/{sample['total']}，{sample['up']} 只收涨（{participation:.1%}），"
             f"相对市场 {margin:+.1f} 个百分点，中位涨幅 {sample['mid']:+.2f}%。",
             f"大单净额 {flow}，{_change(nets)}。{trail}"]
    hint = _headline(model, day) if model else ""
    if hint:
        lines.append("同日新闻线索　"+hint+"。不据此认定涨跌原因。")
    elif _number(ai, 0, 100):
        lines.append("没有与原题、媒体和日期同时匹配的新闻，驱动待核。")
    lines.append("**下一交易日**　"+watch)
    return lines


def _brief(a):
    day = a.day
    heat, old, llm, version = _themes(a.root, day, a.days[-2] if len(a.days)>1 else None, a.now)
    prices = fixed_table(a, "tushare_daily", day, ["pct_chg"], 4000)
    pct = {c: float(p) for c,p in zip(prices.ts_code, prices.pct_chg)
           if _number(p, -100, 1e5)}
    flows = []
    for d in reversed(a.days[-5:]):
        try:
            flows.insert(0, money(a, d).to_dict())
        except BAD:
            break
    if not flows or len(pct)<4000:
        return ""
    market = sum(p>0 for p in pct.values())/len(pct)
    groups = _samples(a, [name for kind,name in heat if kind=="concept"])
    counts, cards, more, breadth, switches = [], [], [], [], []
    date = a.now.strftime("%Y-%m-%d")
    for kind, caption in KINDS.items():
        ranked = sorted((key for key, r in heat.items()
                         if key[0]==kind and _number(r["heat_score"], 0, 100)),
                        key=lambda k:(-heat[k]["heat_score"],k[1]))
        rows = []
        for i,key in enumerate(ranked, 1):
            r = heat[key]
            if i == 1 or r["heat_score"] != heat[ranked[i-2]]["heat_score"]:
                rank = i
            x = _measure(r, groups.get(key), pct, flows)
            if x:
                x["market"] = market
                rows.append((key, x, rank))
        counts.append(f"{caption} {len(rows)}/{len(ranked)}")
        if rows:
            pairs = [x["nets"][-2:] for _, x, _ in rows if len(x["nets"]) >= 2]
            if pairs:
                pos = sum(u < 0 < v for u, v in pairs)
                neg = sum(u > 0 > v for u, v in pairs)
                narrow = sum(u < v < 0 for u, v in pairs)
                switches.append(f"{caption}共 {len(pairs)} 个可比，{pos} 个由负转正，"
                                f"{neg} 个由正转负，另有 {narrow} 个流出收窄但仍为负。")
            cards.append(rows[0])
            front = [item for item in rows if item[2] <= 10]
            more.extend(item for item in front if item[0] != rows[0][0])
            if front:
                backed = sum(x["nets"][-1] > 0 and x["up"]*2 > x["n"] for _,x,_ in front)
                breadth.append(f"{caption} {backed}/{len(front)}")
    if version != _stamp(a.root/"theme_heat.db") or not cards:
        return ""
    written = datetime.fromtimestamp(version[3]/1e9, SHANGHAI)
    if written > datetime.now(SHANGHAI):
        return ""
    # Give the reader a counterexample, without selecting the same story twice.
    seen = {k[0]: _condition(x)[0] for k,x,_ in cards}
    leaders = len(cards)
    for item in sorted(more, key=lambda y:y[2]):
        tag = _condition(item[1])[0]
        lead = seen[item[0][0]]
        if tag != lead and (tag in ("上涨却净流出","净流入但涨幅中位数未转正","单日修复")
                            or tag == "涨势有资金配合" and lead == "上涨却净流出"):
            cards.append(item)
            break
    out = [f"## 板块复盘 · {date}"]
    if written > a.now:
        # A multi-date database can be updated after an archived report. Its
        # created_at is not sufficient to reconstruct an earlier intraday version.
        out.append("**历史复算**　热度库后来有写入，仅反映现存日记录，无法确认当时版本。")
    out.append(f"市场日线 {len(pct):,} 只，收涨 {market:.1%}。")
    if breadth:
        out.append("量化热度前十名（含并列）中，收涨过半且大单净流入的占比为"
                   + "、".join(breadth)+"。分母仅含可核对的方向。")
    if switches:
        out.append("**大单方向与上日相比**　"+"".join(switches))
    out.append("先看各榜通过核对的最高分，再看前十名中的分歧。"
               if len(cards)>leaders
               else "各取通过核对的最高分。未发现额外的可比反例，不外推至全市场。")
    for key,x,rank in cards:
        out.extend(_card(key, heat[key], x, old.get(key,{}), llm.get(key,{}), date, rank))
    if not any(_headline(llm[k], date) for k,_,_ in cards if k in llm):
        for k,x,rank in sorted(more, key=lambda y:y[2]):
            hint = _headline(llm[k], date) if k in llm else ""
            if hint:
                out.append(f"**另一个同日新闻线索**　{KINDS[k[0]]} {k[1]} · {hint}。"
                           f"同股样本 {x['up']}/{x['n']} 收涨，大单 {_amount(x['nets'][-1])} 亿。"
                           "仅核对原题和日期，未确认因果。")
                break
    out.append(f"> 北京时间 {a.now:%H:%M} · 同股核对通过/热度样本　{'、'.join(counts)}。"
               "热度排名含冷门，不计置顶。AI 只评部分方向，资金、广度与评分有重合。"
               "MA20 占比与收涨比例分母不同。"
               "行业用当期申万二级或基础行业，概念用同花顺周成分。去重后至少 5 只、覆盖九成。"
               f"TuShare 大单含超大单，最长可核对区间 {a.days[-len(flows)]} 至 {day}，箭头为上日到今日估算。"
               "概念与行业可能重叠，金额不相加。")
    return "\n\n".join(out)


def _diagnostic(a, candidates):
    from app.strategy.sector_diagnosis import STATES

    doc = diagnosis(a, a.day)
    if (doc["date"] != a.day or len(a.days) < 5 or doc["flow_map"]["dates"][-5:] != a.days[-5:]
            or doc["n_total"] != len(doc["sectors"])):
        return ""
    cols = {r["sector"]: r for r in doc["sectors"]}
    flows = [r for r in doc["flow_rows"] if r.get("kind") == "行业"]
    by_name = {r["sector"]: r for r in flows}
    if len(cols) != doc["n_total"] or len(by_name) != len(flows):
        return ""
    valid = {}
    for name,r in cols.items():
        f = by_name.get(name,{})
        seq = f.get("net_seq")
        if (not label(name) or r.get("state") not in STATES or type(seq) is not list or len(seq)!=5
                or not all(_number(x) for x in seq) or not _number(r.get("net_today"))
                or not _number(r.get("net5")) or not _number(r.get("ma5"),0,100)
                or not _number(r.get("n"), MIN_GROUP, 10000) or f.get("n") != r["n"]
                or f.get("f1d") != r["net_today"] or f.get("net5") != r["net5"]
                or abs(seq[-1]-r["net_today"]) > .05001 or abs(sum(seq)-r["net5"]) > .30001):
            continue
        valid[name] = r
    if not valid:
        return ""
    counts = Counter(r["state"] for r in valid.values())
    chosen = list(dict.fromkeys(n for n in candidates if n in valid))[:2]
    for state in ("顶背离","健康上行","暗流","高位回调","洗盘谷底"):
        if len(chosen)>=4:
            break
        if counts[state] and not any(valid[n]["state"]==state for n in chosen):
            chosen.append(max((n for n in valid if valid[n]["state"]==state),
                              key=lambda n:abs(valid[n]["net5"])))
    lines = [f"### 板块诊断复核 · {a.day}",
             f"申万二级 {len(valid)}/{len(cols)} 个行业可核对。"
             + "，".join(f"{s} {counts[s]} 个" for s in ("健康上行","暗流","顶背离"))+"。"]
    for n in chosen:
        r = valid[n]
        role = "与候选行业同名" if n in candidates else "全行业对照"
        prev, last = by_name[n]["net_seq"][-2:]
        # Archive series is rounded to tenths. Never infer a crossing from a rounded zero.
        direction = f"（较上日{_change([prev,last])}）" if prev and last and prev != last else ""
        caution = ("今日与五日累计方向相反，先等价格与资金重新一致。" if r["net5"]*r["net_today"] < 0
                   else "若多数股失守 MA5 或大单转负，留意扩散减弱。" if r["state"]=="健康上行"
                   else "仍要看大单能否继续为正、价格能否跟上。" if r["state"]=="暗流" and r["net_today"]>0
                   else "先看大单能否转正，再核对站上 MA5 的家数是否扩散。" if r["net_today"]<=0
                   else "次日再核对大单方向和 MA5 广度，单日不能确认反转。")
        lines.append(f"- **{n} · {r['state']}**（{role}）站上 MA5 的比例 {r['ma5']:.1f}%，"
                     f"当日大单 {_amount(r['net_today'])} 亿{direction}，五日合计 {_amount(r['net5'])} 亿。{caution}")
    lines += ["",f"> 北京时间 {a.now:%H:%M} 核对板块诊断缓存。按各日历史成分估算，"
              "与早版固定成分分开看。状态是观察线索，不改变选股排序和风控。"]
    return "\n".join(lines)


def section(cache, day, *, candidates=None, now=None):
    """None selects the full close edition. An empty selection still gets risk context."""
    try:
        now = now or datetime.now(SHANGHAI)
        if (now.utcoffset() is None or now.astimezone(SHANGHAI).hour < 15
                or now.astimezone(SHANGHAI).strftime("%Y%m%d") != day
                or cached_session(cache, now) != (True, day)):
            return ""
        now = now.astimezone(SHANGHAI)
        try:
            days, versions = v3_series.calendar(cache, now)
        except BAD:
            days, versions = [day], {}
        if not days or days[-1] != day:
            return ""
        a = Archive(cache, now, days[-5:])
        a.versions.update(versions)
        result = _brief(a) if candidates is None else _diagnostic(a, candidates)
        a.check()
        return result if cached_session(cache, now) == (True, day) else ""
    except Exception as exc:
        log.warning("板块复核未通过，保留原报告 (%s)", type(exc).__name__)
        return ""
