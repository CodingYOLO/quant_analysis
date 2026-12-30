"""Small read-only context for existing briefs. No provider fetches or model calls."""
from __future__ import annotations

from datetime import datetime
import math

import pandas as pd

from app.strategy.chat_research import factor_snapshot
from mcp_server import v3_series
from mcp_server.factor_screen_preview import cached_session
from mcp_server.v3_research import Archive, BAD, SHANGHAI, fixed_table, money


def _turnover(frame):
    values = pd.to_numeric(frame.amount, errors="coerce")
    total = float(values.sum()) / 100000  # TuShare daily 千元 → 亿元
    if not math.isfinite(total) or not values.ge(0).fillna(False).all() or total <= 0:
        raise ValueError
    return total


def _activity(archive, daily):
    pct = pd.to_numeric(daily.pct_chg, errors="coerce").replace([math.inf, -math.inf], None).dropna().astype(float)
    lines = []
    if len(pct):
        lines.append(f"涨跌有效{len(pct)}/{len(daily)}，上涨{(pct>0).sum()}，下跌{(pct<0).sum()}，"
                     f"平盘{(pct==0).sum()}，上涨占比{(pct>0).mean():.1%}，涨幅中位{pct.median():+.2f}%")
    try:
        total = _turnover(daily)
    except BAD:
        return lines + ["成交额数据不全，不判断量能"]
    lines.append(f"日线样本成交额{total:.1f}亿元（含北交所时不能与沪深两市混比）")
    amounts = []
    for d in reversed(archive.days[:-1][-20:]):
        try:
            amounts.append(_turnover(fixed_table(archive, "tushare_daily", d, ["amount"], 4000)))
        except BAD:
            break  # Never skip a gap and silently shift the window.
    for n in (5, 20):
        if len(amounts) >= n:
            mean = sum(amounts[:n]) / n
            lines.append(f"此前{n}个交易日各自日线样本均额{mean:.1f}亿，基准日相对均额{total/mean-1:+.1%}")
        else:
            lines.append(f"此前{n}日均额不可比（连续{len(amounts)}日可用）")
    return lines


def _sectors(frame, flows):
    """Use the close's industry mapping, distinguish breadth from matched money coverage."""
    market = frame.dropna(subset=["pct_chg", "industry"]).copy()
    market = market[market.industry.astype(str).str.strip().ne("")]
    if market.empty:
        return ["行业映射不可用"]
    grouped = market.groupby("industry", observed=True)
    board = grouped.pct_chg.agg(["size", "median"])
    board["up"] = market.pct_chg.gt(0).groupby(market.industry, observed=True).mean()
    board = board[board["size"] >= 3].copy()
    usable = market.set_index("ts_code")
    cols = list(flows.columns)
    if cols:
        joined = usable[["industry"]].join(flows).dropna(subset=cols)
        totals = joined.groupby("industry", observed=True)[cols].sum(min_count=1)
        board["matched"] = joined.groupby("industry", observed=True).size()
        board["net"] = totals[cols[-1]]
    else:
        board["net"] = float("nan")
    lines = [f"基准日行业映射，有效≥3只的行业{len(board)}个，映射{len(market)}/{len(frame)}只。"
             "涨幅中位前二、末一及资金两端各一，去重。"]
    if cols:
        lines.append("大单含超大单净额估算，亿元，按共同样本从早到晚 " + "、".join(cols)
                     + ("，非持仓。" if len(cols)==3 else "，只核实单日。"))
    else:
        lines.append("大单资金缺失，不推断资金。")
    picked = [*board.nlargest(2, "median").index, *board.nsmallest(1, "median").index,
              *board.net.dropna().nlargest(1).index, *board.net.dropna().nsmallest(1).index]
    for name in dict.fromkeys(picked):
        r = board.loc[name]
        text = f"{name} 中位{r['median']:+.2f}%，上涨{r['up']:.1%}（{int(r['size'])}只）"
        if pd.notna(r.net):
            text += f"，匹配{int(r.matched)}只，净额" + "、".join(f"{v:+.2f}" for v in totals.loc[name, cols])
        lines.append(text)
    return lines


def _examples(frame, flows):
    # Contrast evidence for a small non-personal sample, never send the entire screen.
    rows = frame.dropna(subset=["industry", "name", "rps120", "ma20", "amount", "pct_chg"])
    rows = rows[(rows.rps120 >= 70) & (rows.close > rows.ma20) & (rows.ma20 > 0) & (rows.amount > 0)]
    rows = rows.sort_values(["amount", "ts_code"], ascending=[False, True])
    lines = [f"横向核对样本（非入选建议）有名称、行业和有效量价，RPS120≥70且收盘>MA20共{len(rows)}只，"
             "按成交额取不同行业前三，均为原价口径。未筛公告和事件风险。"]
    for row in rows.drop_duplicates("industry").head(3).itertuples():
        item = (f"{row.name}({row.ts_code}) {row.industry}，RPS120 {row.rps120:.2f}，"
                f"收{row.close:.2f}元，MA20 {row.ma20:.2f}元，涨幅{row.pct_chg:+.2f}%，成交{row.amount/100000:.1f}亿")
        if len(flows.columns) and row.ts_code in flows.index:
            item += f"，当日大单净额估算{flows.loc[row.ts_code].iloc[-1]:+.2f}亿"
        lines.append(item)
    return lines


def close_context(cache, today, session, *, now=None):
    """Require a known calendar. Never silently advance a missing close or use today's unfinished bar."""
    now = (now or datetime.now(SHANGHAI)).astimezone(SHANGHAI)
    if today != now.strftime("%Y%m%d") or session not in ("pre", "mid", "post", "closed"):
        return ""
    opened, day = cached_session(cache, now)
    if (not day or day > today or (session != "closed" and (
            not opened or (day == today) != (session == "post")))):
        return "未核实对应的完整收盘，不补用其他日期。"
    days, versions = [day], {}
    try:
        calendar, versions = v3_series.calendar(cache, now)
        if calendar[-1] != day:
            return "交易日历不一致，暂停收盘比较。"
        days = calendar[-21:]
    except BAD:
        pass
    a = Archive(cache, now, days)
    daily = fixed_table(a, "tushare_daily", day, ["pct_chg", "amount"], 4000)
    lines = [f"基准交易日 {day} 已收盘，非实时。站内 TuShare 日线，读取于北京时间{now:%Y-%m-%d %H:%M}。"]
    lines.extend(_activity(a, daily))
    if session != "post":
        base_count = len(lines)
        try:
            frame, meta, source = factor_snapshot(cache, now, day, ())
            frame = frame.merge(daily, on="ts_code", validate="one_to_one")
            if len(frame) != len(daily):
                raise ValueError("inconsistent universe")
            frame = frame.replace([math.inf, -math.inf], float("nan"))
            flows = {}
            for key in reversed(days[-3:]):
                try:
                    flows[key] = money(a, key)
                except BAD:
                    break
            if len(flows) < 3:
                flows = {day: flows[day]} if day in flows else {}
            paired = pd.DataFrame(dict(sorted(flows.items()))).dropna()
            lines.append("站内 v45 收盘因子，文件更新时间 " + meta["modified_at_shanghai"])
            lines.extend(_sectors(frame, paired))
            lines.extend(_examples(frame, paired))
            source.check()
        except BAD:
            lines = lines[:base_count] + ["同日因子未通过交叉检查，行业与个股待核实。"]
    a.check()
    v3_series.checked_calendar(versions)
    if cached_session(cache, now) != (opened, day):
        raise ValueError("calendar changed")
    return "\n".join(lines)
