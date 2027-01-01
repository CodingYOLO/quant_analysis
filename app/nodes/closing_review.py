"""Render a verified end-of-day selection without another inference or quote fetch."""
from datetime import datetime
import logging

from app.strategy.closing_pool import Pending, SHANGHAI
from app.strategy.stock_pool import _POOL_MIN_FOCUS


def _ratio(group):
    n = group["n"]
    return f"{group['above']}/{n}（{group['above']/n:.1%}）" if n else "缺失"


def _text(s):
    return " ".join(str(s).split()).replace("|", "｜").replace("<", "＜").replace(">", "＞")


def flow_reading(nets, change):
    """Signs use full precision. No conclusion about the identity of the buyer."""
    today, prev = nets[-1], nets[-2]
    if today > 0:
        label = "由负转正" if prev < 0 else "当日净流入"
    elif today < 0:
        label = ("由正转负" if prev > 0 else "净流出收窄，仍为负" if today > prev
                 else "净流出扩大" if prev < 0 and today < prev else "当日净流出")
    else:
        label = "当日净额为零"
    if change > 0 and today < 0:
        label += "，价涨资金净流出"
    elif change < 0 and today > 0:
        label += "，价跌资金净流入"
    if today > 0 and sum(nets) < 0:
        label += "，五日累计仍为负"
    if today < 0 and sum(nets) > 0:
        label += "，五日累计仍为正"
    return label


def _amount(value):
    if value == 0:
        return "0"
    if abs(value) < .01:
        return "微正" if value > 0 else "微负"
    return f"{value:+.2f}"


def _headline(x, candidates, regime):
    meta = x["meta"]
    if not meta["matched"]:
        return "初筛无匹配"
    if not meta["qualified"]:
        return f"有效样本均未达{_POOL_MIN_FOCUS:g}分"
    if not x["eligible"]:
        return "入池后无重点资格"
    if not x["review_count"]:
        return "本批未送审"
    if not candidates:
        return "本批送审项均被否决"
    active = sum(bool(regime.can_open and c.trade_plan.position_pct > 0) for c in candidates)
    return f"待确认{active}只，限观察{len(candidates)-active}只" if active else f"仅观察{len(candidates)}只"


def _candidate(c, item, regime):
    f, flows, touch = c.factors, item["nets"], item["test"]
    allowed = regime.can_open and c.trade_plan.position_pct > 0
    mode = "待确认" if allowed else "仅观察"
    out = [
        "", f"### {_text(c.name)} · {c.code[:6]}　{mode}",
        f"全池第 {item['rank']} 名 · 重点分 {item['score']:.1f} · {_text(c.theme or '行业缺失')}",
        "",
        f"- **入池依据**　{_text(item['strategy'])}。收盘 {f.close:.2f} 元，"
        f"当日 {f.pct_change:+.2f}%，RPS50 为 {f.rps50:.1f}，风险扣分 {item['penalty']:.1f}。",
        f"- **资金核对**　{flow_reading(flows, f.pct_change)}。五日累计 {_amount(sum(flows))} 亿元，"
        f"其中 {sum(v > 0 for v in flows)} 天为正。按前两日、随后两日、当日拆分为 "
        f"{_amount(sum(flows[:2]))}、{_amount(sum(flows[2:4]))}、{_amount(flows[4])} 亿元。",
    ]
    if touch:
        out.append(f"- **回踩核对**　前日 MA5 为 {touch['level']:.3f} 元，日低 {touch['low']:.2f} 元，"
                   f"成交量为此前五日均量的 {touch['volume']:.2f} 倍。{touch['label']}。")
    else:
        out.append("- **回踩核对**　连续可比价量不足，无法判断。")
    if item["ma20"]:
        trend = "上方" if f.close > item["ma20"] else "下方" if f.close < item["ma20"] else "处"
        out.append(f"- **中期背景**　收盘在当日 MA20（{item['ma20']:.3f} 元）{trend}。")
    if touch and touch["label"] == "缩量触线收回":
        check = f"下一交易日复核能否守住本次低点 {touch['low']:.2f} 元并放量回升，跌破该低点则本次承接判断失效。"
    elif touch and touch["label"] == "收盘失守":
        check = f"前日 MA5 已失守，需先收复 {touch['level']:.3f} 元。未收复前不认定企稳。"
    elif touch:
        check = f"观察回落至 {touch['level']:.3f} 元附近时能否缩量并收回。收盘失守则不支持该回踩假设。"
    else:
        check = "等待可比量价补齐，暂不推断支撑。"
    out.append(f"- **次日核验**　{check}")
    if not allowed:
        out.append("- **限制**　暂不进入行动清单，价格走强不能解除风控。")
    if allowed and c.debate and c.debate.bull_points:
        out.append("- **模型观点，需核实**　" + _text(c.debate.bull_points[0]))
    if c.risk_flags:
        out.append("- **风险与反证**　" + "。".join(_text(v) for v in dict.fromkeys(c.risk_flags)))
    return out


def build_review(state):
    x = state.closing
    m, regime = x["meta"], state.market_regime
    passed, veto = state.candidates, state.debate.get("vetoed", 0)
    if (m["day"] != state.trade_date or len(passed) + veto != x["review_count"]
            or len(state.debate.get("rejections", [])) != veto
            or state.debate.get("passed", 0) != len(passed)
            or len({c.code for c in passed}) != len(passed)
            or any(c.code not in x["evidence"] for c in passed)):
        raise Pending("送审与风控结果未对齐")
    x["headline"] = _headline(x, passed, regime)
    mode = "暂停开仓，所有结果只作观察" if not regime.can_open else "逐只核对风险限制"
    low, high = m["bounds"]
    lines = [
        f"# 盘后选股 · {m['day']}",
        "", f"**{x['headline']}**　{regime.label}。{mode}。",
        "", "## 市场环境",
        f"- 站上 MA5　{_ratio(m['ma5'])}。站上 MA20　{_ratio(m['ma20'])}。",
        f"- MA5 分层　微盘（低于 {low} 亿）{_ratio(m['size']['微盘'])}，"
        f"中盘 {_ratio(m['size']['中盘'])}，大盘（高于 {high} 亿）{_ratio(m['size']['大盘'])}。",
        f"- 市场判断　{_text(regime.reason or '依据未返回')}。选股池建池时采用{m['label']}口径。",
    ]
    big, small = m["size"]["大盘"], m["size"]["微盘"]
    if big["n"] and small["n"]:
        gap = big["above"]/big["n"] - small["above"]/small["n"]
        lines.append(f"- 大盘与微盘站上 MA5 的比例相差 {gap*100:+.1f} 个百分点（大盘减微盘）。"
                     "单日截面不能确认风格切换。")
    sectors = [s for s in state.sector_stats if s.board_type == "industry" and s.stock_count > 0]
    if sectors:
        lines += ["", "### 相关行业", "按站内行业热度取前三，热度与大单净额分别观察。"]
        for s in sorted(sectors, key=lambda s: -s.heat_score)[:3]:
            lines.append(f"- {_text(s.industry)}　热度 {s.heat_score:.1f}，近三日热度变化 "
                         f"{s.heat_score_delta_3d:+.1f}，阶段 {_text(s.phase or '未知')}。")
    extra = ""
    try:
        from app.config import get_settings
        from app.nodes.sector_brief import section
        extra = section(get_settings().cache_dir, state.trade_date,
                        candidates=[c.theme for c in passed if getattr(c, "theme", None)])
    except Exception as exc:
        logging.getLogger(__name__).warning("跳过行业复核 (%s)", type(exc).__name__)
    lines.extend(["", extra or "> 本次未取得通过核对的同日板块诊断，不沿用旧判断。"])
    lines.extend([
        "", "## 筛选过程",
        f"- 信号样本 {m['signals']}，策略匹配 {m['matched']}，其中证据缺失 {m['excluded']}。",
        f"- 完整评分 {m['matched']-m['excluded']}，其中低于 {_POOL_MIN_FOCUS:g} 分 "
        f"{m['matched']-m['excluded']-m['qualified']}，达标 {m['qualified']}，入池 {m['rows']}。",
        f"- 重点资格 {x['focus']}。本轮从{'重点资格' if regime.can_open else '全池观察'}中取前 "
        f"{x['review_count']} 只送审，风控否决 {veto}，保留 {len(passed)}。",
    ])
    if m["excluded"]:
        lines.append("- 缺少评分或资金证据的标的未参与评分，不能视作低分。")
    if veto:
        for reason in state.debate.get("rejections", []):
            lines.append(f"- **否决**　{_text(reason)}")
    if passed:
        lines += ["", "## 同批比较", "按风险调整后重点分排列，同分并列，排名保留原池位置。"]
        groups = [x["evidence"][c.code] for c in passed]
        support = sum(r["nets"][-1] > 0 and sum(r["nets"]) > 0 for r in groups)
        touch = sum(bool(r["test"] and r["test"]["label"] == "缩量触线收回") for r in groups)
        lines += ["", f"保留的 {len(passed)} 只中，{support} 只当日和五日累计净额均为正，"
                  f"{touch} 只满足缩量触及并收回前日 MA5。资金窗口有重叠，不按两份独立证据计分。"]
        for c, item in zip(passed, groups):
            lines.extend(_candidate(c, item, regime))
    else:
        lines += ["", "## 下一交易日", "先看上涨能否扩散到更多行业，再看短期均线广度与资金能否同步改善。"
                  "本批没有通过全部条件的观察对象，不递补未审标的。"]
    lines += [
        "", "## 数据口径",
        f"北京时间 · v45 文件时间 {m['factor_time']}，建池 {m['built']}，"
        f"生成 {datetime.now(SHANGHAI):%Y-%m-%d %H:%M:%S}。",
        f"站内 TuShare 日线、每日指标、大单与超大单净额估算（{m['days'][0]} 至 {m['day']}）及 v45。"
        f"因子表 {m['sample']} 条，市值按流通市值分层，均线含当日，按各自有效样本计算。"
        "日线未复权，除权除息可能影响比较。日线不能确认盘中承接顺序，大单净额无法证明机构行为。"
        "重点分不表示胜率。未检出预警不能排除未覆盖的公告风险。仅供研究。",
    ]
    if state.meta.errors:
        lines.append(f"\n本批另有 {len(state.meta.errors)} 项运行警告，需核查日志。")
    return "\n".join(lines) + "\n"
