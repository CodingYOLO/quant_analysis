"""讲解模块（2026-08-02 用户定档：**讲解不是结论**）。

设计约束（违反即模块失败）：
· 结论型（"今天偏松·可以积极些"）会让用户跳过数据看结论·手感永远建立不起来——禁止；
· 讲解型（"X 处于什么位置 + 这个位置在传导链条上意味着什么"）是教用户怎么读——唯一允许的形态；
· 摘要只放页面**底部**（用户先自己读一遍数据形成判断·讲解做校正而非替代）；
· 回看模式同样可生成（输入是该日 point-in-time 行·回看 20240924 这类关键日是最高效的学习方式）。

功能：
  read_liquidity  同日融资分层与股票市场对照，纯计算，不送模型
  score_breakdown  「为什么是 64?」——纯数学拆解·不用 LLM
  daily_explain    「今天发生了什么」——LLM·3-5句·禁词硬校验
  (卡片级「这是什么」在 registry.EXPLAIN·静态·也不用 LLM)
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from math import isfinite
from statistics import mean, median

from app.macro.registry import LIQUIDITY_FIELDS, REPO_EXTRA

from app.macro import store

logger = logging.getLogger(__name__)

# 用户点名的禁用词（出现任何一个 = 越界成结论型/建议型 → 重试一次·仍犯则如实报错）
FORBIDDEN = ("建议", "应该", "可以考虑", "看多", "看空", "加仓", "减仓", "机会",
             "风险偏好上升", "风险偏好下降")


# ──────────────────────────────────────────────
# ①「为什么是 64?」——分层得分拆解（纯计算）
# ──────────────────────────────────────────────

def score_breakdown(layer: str, date: str) -> dict:
    """把某层得分拆到指标：谁拉高、谁拉低、权重各多少。

    数学恒等式：score = Σ(adj×w)/Σw = 50 + Σ pull，其中
    pull_i = (adj_i − 50) × w_i / Σw —— 每个指标相对"中性50"的署名贡献，
    Σpull 精确等于 score−50，用户能核账。
    """
    from app.macro.service import _adj, _score_state
    d = date
    metas = [m for m in store.get_meta() if m["layer"] == layer and m["code"] not in REPO_EXTRA]
    rows = store.read_panel(d)
    part, excluded = [], []
    for m in metas:
        row = rows.get(m["code"])
        if row is None:
            excluded.append({"code": m["code"], "name": m["name_cn"], "reason": "当日无数据"})
            continue
        ok, why = _score_state(m, row, d)
        if not ok:
            excluded.append({"code": m["code"], "name": m["name_cn"],
                             "reason": why or "未参与"})
            continue
        part.append((m, row))
    if not part:
        return {"ok": True, "layer": layer, "date": d, "score": None,
                "items": [], "excluded": excluded, "note": "该层当日无参与评分的指标"}

    wsum = sum(m["weight"] for m, _ in part)
    items = []
    for m, row in part:
        adj = _adj(row["pctile_750"], int(m["direction"]))
        items.append({
            "code": m["code"], "name": m["name_cn"], "direction": int(m["direction"]),
            "pctile": row["pctile_750"], "adj": adj,
            "weight": m["weight"], "weight_pct": round(m["weight"] / wsum * 100, 1),
            # 相对中性50的署名贡献：>0 拉高·<0 拉低
            "pull": round((adj - 50) * m["weight"] / wsum, 2),
        })
    items.sort(key=lambda x: -x["pull"])
    score = round(50 + sum(x["pull"] for x in items), 2)
    return {"ok": True, "layer": layer, "label": store.LAYER_LABELS.get(layer, layer),
            "date": d, "score": score, "items": items, "excluded": excluded,
            "note": "score = 50 + Σ各指标拉动(拉动=(好坏分位−50)×权重占比)·可逐项核账"}


# ──────────────────────────────────────────────
# ②「今天发生了什么」——LLM 讲解（禁词硬校验）
# ──────────────────────────────────────────────

# ⚠️空输出排查实录（2026-08-02·当时误判为荐股过滤·实测纠正）：真凶是 **deepseek-v4-flash
# 对数据分析类任务自动进入思考模式**——finish_reason=length·reasoning_content 1041字·
# content 0字：max_tokens=700 全被思考吃光·正文没开始写就截断。偶发"成功"只是那次思考短。
# 修法：max_tokens 给足(2500) + 空content且length截断时加倍重试。禁词清单仍**只放输出侧**
# 校验(validate_text)——prompt 里列敏感词没必要冒过滤风险。
# 讲解质量定档(2026-08-02 用户反馈"太模糊太晦涩·学不到东西")：
# 套话式传导("收紧金融条件")只报通道名不讲因果·必须逐步走链并落到"对流入流出A股的钱"上。
_SYSTEM = """你是一位宏观数据讲解老师。读者是一位正在学习独立分析宏观数据的普通投资者，不熟悉术语。
任务：从当天数据里挑 3-4 条最重要的信息，每条讲透。每条固定用这四段结构（保留【】标题）：

【现象】指标名=数值（分位X，即比过去三年约X%的日子更高/更低）——一句白话说这个数是高是低、罕不罕见。
【怎么传导】把因果链完整写出来，形如"A高了 → 所以B → 于是C → 最终D"。每一步都要说清"为什么
会导致下一步"，像给完全外行讲一样，不许跳步。可以打比方。
【落到A股的钱上】明确说这条链的终点对"进出A股的钱"意味着什么：是哪类钱（外资、融资盘、
场外基金申购、居民存款搬家）、走什么通道、变多还是变少、大概快慢（当天就反应还是要几个月）。
只描述机制，不给任何操作含义。
【配合看】指出面板上应同时看哪1-2个其它指标来验证这条链，并说"如果链条成立，那个指标应该长什么样"。

硬性要求：
1. 禁用模糊套话："收紧/放松金融条件""风险偏好""流动性环境""承压""边际"——必须换成具体白话；
   说"资金"必须说清是哪里的资金（银行间的钱/股市里的钱/居民的钱）。
2. 数字只能来自输入数据，不能编造。
3. 挑选优先级：标了异动的 > 分位≥90或≤10的 > 传导链路上的关键堵点。
4. 属于教学讲解，不涉及任何交易或资产配置内容。
5. 措辞规范（最重要·输出前逐词自查）：全程只用**描述句**。以下词语一个都不能出现：
   建议、应该、可以考虑、看多、看空、加仓、减仓、机会、风险偏好上升、风险偏好下降。
   替代写法：指示句"应该关注X"→描述句"X 是这条链的验证点"；"存在机会/风险"→"历史上
   这种位置通常伴随…"；涉及仓位买卖的内容一律不写。【配合看】固定句式
   "可观察X；若此链成立，X 通常呈现…"。
6. 直接输出，条与条之间空一行，不要开场白和结尾语。"""


def daily_explain(date: str, force: bool = False) -> dict:
    """生成（或读缓存）某日讲解。回看日期同样可用——输入本就是该日 point-in-time 行。"""
    store.init_db()
    from app.macro.service import resolve_date
    d = resolve_date(date)
    if not d:
        return {"ok": False, "error": "宏观库为空"}
    cached = store.read_summary(d)
    if cached and cached.get("explain") and not force:
        return {"ok": True, "date": d, "text": cached["explain"],
                "model": cached.get("model", ""), "cached": True}

    payload = _build_llm_input(d)
    text, model = _call_llm(payload)
    bad = [w for w in FORBIDDEN if w in text]
    if bad:                                        # 越界 → 带着违规反馈重试一次
        logger.warning("[macro] 讲解命中禁词 %s·重试", bad)
        # 重试反馈不回传违规词本身(避免把敏感词注入上下文)·只描述违规类型
        text, model = _call_llm(payload + "\n\n注意：上一版含有指示/建议式措辞或仓位类词汇，"
                                          "违反了措辞规范第5条。全部改为纯描述句重写。")
        bad = [w for w in FORBIDDEN if w in text]
        if bad:
            return {"ok": False, "date": d,
                    "error": f"LLM 两次输出均含禁词{bad}·按纪律不展示(讲解不是结论)"}
    store.upsert_summary(d, "", "", "", model)
    _save_explain(d, text)
    return {"ok": True, "date": d, "text": text, "model": model, "cached": False}


def _build_llm_input(d: str) -> str:
    """当日全量指标态 → 紧凑输入。只含库内数据·不联网。"""
    metas = {m["code"]: m for m in store.get_meta() if m["code"] not in REPO_EXTRA}
    rows = store.read_panel(d)
    lines = [f"日期 {d}",
             "[传导链路参考] 美联储路径(美债2Y)→中美利差→离岸人民币→LPR政策空间→银行间利率；"
             "社融/M1(信用扩张)→银行间FDR007(银行间的钱贵不贵)→两市成交额(股市里的钱活跃度)；"
             "融资余额/市值(杠杆盘)与宽基ETF申购(场外的钱)→两市成交额"]
    for r in store.read_scores(d):
        if r["score"] is not None:
            lines.append(f"[层] {r['layer']} 得分{r['score']} ({r['n_part']}/{r['n_total']}参与)")
    for code, m in metas.items():
        row = rows.get(code)
        if not row or row.get("value") is None:
            continue
        seg = (f"{m['name_cn']}={row['value']}{m['unit'] or ''}"
               f" 分位{row['pctile_750'] if row['pctile_750'] is not None else '样本不足'}"
               f" 1日变动{row['chg_1d'] if row['chg_1d'] is not None else '—'}")
        if row.get("anomaly"):
            seg += f" ⚡异动{'↑' if row['anomaly'] > 0 else '↓'}"
        if int(m["direction"]) == -1:
            seg += "（高=偏空口径）"
        elif int(m["direction"]) == 0:
            seg += "（中性口径）"
        lines.append(seg)
    return "\n".join(lines)


def _call_llm(user_input: str) -> tuple[str, str]:
    from app.llm.client import LLMClient
    client = LLMClient()
    # ⭐关闭思考模式(实测 thinking:disabled 有效·reasoning=0)：v4-flash 对四段结构任务
    # 思考失控膨胀(7900字·把全文在思考里起草一遍)·加预算到16000也要跑5-10分钟——按钮不可用。
    # 关思考后秒级返回·预算只需覆盖正文(四段×4条≈1200字)。留2次重试防偶发空。
    for max_tok in (2000, 4000):
        text = client.chat(
            messages=[{"role": "system", "content": _SYSTEM},
                      {"role": "user", "content": user_input}],
            task_type="flash", temperature=0.1, max_tokens=max_tok,
            extra_body={"thinking": {"type": "disabled"}},
        )
        text = (text or "").strip()
        if text:
            return text, getattr(client, "_last_model", "") or "flash"
        logger.warning("[macro] 讲解返回空(max_tokens=%d)·加倍重试", max_tok)
    return "", "flash"


def _save_explain(d: str, text: str) -> None:
    with store._conn() as con:
        con.execute("UPDATE macro_summary SET explain=? WHERE trade_date=?", (text, d))


def validate_text(text: str) -> list[str]:
    """禁词检查（供测试与外部复用）。"""
    return [w for w in FORBIDDEN if w in text]


# 流动性传导。仅用已有面板分区。端点差值按面板交易日定位，利率差单位 BP。
# 两融按可见日取上一交易日，其他数据严格要求当日，缺口不跨日拼接。
TERMS = ("001", "007", "014")
RATES = tuple(prefix + term for term in TERMS for prefix in ("fr", "fdr"))
LAGGED = {"margin_balance", "margin_buy_ratio"}
METRICS = tuple(k for k in LIQUIDITY_FIELDS if k not in RATES)
WINDOWS = (1, 5, 20)


def _period(day, days):
    """仅为自然日跨期提醒，不预测顺延后的真实交收日。"""
    start = datetime.strptime(day, "%Y%m%d").date()
    end = start + timedelta(days=days)
    if start.year != end.year:
        return "跨年"
    if (start.month-1)//3 != (end.month-1)//3:
        return "跨季"
    return "跨月" if start.month != end.month else "月内"


def _series(values, scale=1):
    # values 最新在前。只比较固定端点，绝不压缩缺档以凑够窗口。
    current = values[0]
    changes = {}
    for n in WINDOWS:
        prior = values[n] if len(values) > n else None
        changes[str(n)] = (None if current is None or prior is None else
                           round((current-prior)*scale, 6))
    return dict(value=current, delta=changes, path=values[:20][::-1],
                valid=sum(v is not None for v in values[:20]))


def _clean(row, day, prior):
    if not row or row["is_stale"] != 0 or row["trade_date"] != day:
        return None
    code, value = row["code"], row["value"]
    if not isinstance(value, (int, float)) or not isfinite(value):
        return None
    expected = prior if code in LAGGED else day
    if not expected or row["as_of"] != expected:
        return None
    if code in RATES and (row["source"] != "akshare:repo_rate_hist" or value <= 0):
        return None
    if code in ("turnover_total", "margin_balance", "usdcnh", "vix") and value <= 0:
        return None
    if code in ("limit_down_cnt", "adv_dec_ratio", "margin_buy_ratio") and value < 0:
        return None
    return value


def _spread(term, dates, clean, rows):
    fr, fdr = "fr"+term, "fdr"+term
    a, b = clean[fr], clean[fdr]
    values = []
    for day, x, y in zip(dates, a, b):
        run = rows.get((day, fr), {}).get("source_run_id")
        paired = (x is not None and y is not None and run and
                  run == rows[(day, fdr)]["source_run_id"])
        values.append(round(100*(x-y), 6) if paired else None)
    n = int(term)
    bucket = _period(dates[0], n)
    # 只用此前同跨期类型的样本，至少三个往年，避免把某个季末外推成规律。
    past = [(day, v) for day, v in zip(dates[1:], values[1:])
            if v is not None and day[:4] < dates[0][:4] and _period(day, n) == bucket]
    years = len({day[:4] for day, _ in past})
    typical = median(v for _, v in past) if years >= 3 else None
    return dict(term=term, period=bucket, fr=a[0], fdr=b[0], history_n=len(past),
                history_years=years, typical=typical, **_series(values))


def _diagnosis(metrics, terms):
    """保留独立事实，优先显示冲突。不能由相关性认定机构身份或强平。"""
    gap = terms[1]["delta"]["1"]
    price = metrics["median_ret"]["value"]
    breadth = metrics["adv_dec_ratio"]["value"]
    bank = metrics["fdr007"]["delta"]["1"]
    balance = metrics["margin_balance"]["delta"]["5"]
    buy = metrics["margin_buy_ratio"]["delta"]["5"]
    thin = breadth is not None and price is not None and breadth < 1 and price < 0
    strong = breadth is not None and price is not None and breadth > 1 and price > 0
    title = ("下跌家数占优，个股涨跌幅中位数为负" if thin else
             "上涨家数占优，个股涨跌幅中位数为正" if strong else
             "股票端方向不一致或样本不足")
    if gap is not None:
        if gap > 0 and bank is not None and bank <= 0:
            title = "7 天定盘利差扩大，存款类机构利率未升"
        elif gap < 0 and thin:
            title = "7 天定盘利差收窄，股票端仍偏弱"
        elif gap > 0 and thin:
            title = "7 天定盘利差扩大，股票端同时偏弱"
        elif gap > 0 and strong:
            title = "7 天定盘利差扩大，股票端仍偏强"
        elif gap < 0 and strong:
            title = "7 天定盘利差收窄，股票端偏强"
    notes = []
    changes = [t["delta"]["1"] for t in terms if t["delta"]["1"] is not None]
    if changes and min(changes) < 0 < max(changes):
        notes.append("各期限利差有扩有缩，单一期限不能代表整个融资市场。")
    if gap is None:
        notes.append("7 天利差缺少连续两日的同批配对，暂不判断融资分层变化。")
    if balance is not None and buy is not None:
        if balance < 0 and buy < 0:
            notes.append("滞后一期的融资余额和融资买入占比均低于五期前，杠杆参与减弱。")
        elif balance > 0 and buy > 0:
            notes.append("滞后一期的融资余额和融资买入占比均高于五期前，杠杆参与增加。")
        elif balance * buy < 0:
            notes.append("融资余额和融资买入占比较五期前方向相反，存量与参与度分化。")
    if thin and metrics["turnover_total"]["vs20"] is not None:
        notes.append("下跌面较广，沪深成交额高于前 20 日均值，放量不能单独证明承接改善。"
                     if metrics["turnover_total"]["vs20"] > 0 else
                     "下跌面较广，沪深成交额未超过前 20 日均值，关注广度能否先企稳。")
    return title, notes


def diagnose_liquidity(day, dates, rows):
    """dates 为倒序面板交易日。rows 以 (面板日, 指标) 索引，不采用日后观测。"""
    dates = [d for d in dates if d <= day]
    if not dates or dates[0] != day:
        return {"ok": False, "date": day}
    clean = {}
    metrics = {}
    for code in RATES + METRICS:
        series = dates if code in RATES else dates[:61]
        values = [_clean(rows.get((d, code)), d, dates[i+1] if i+1 < len(dates) else None)
                  for i, d in enumerate(series)]
        clean[code] = values
        item = _series(values, 100 if code in RATES or code == "shibor_3m" else 1)
        current = rows.get((day, code), {})
        item.update(as_of=current.get("as_of"), source=current.get("source"),
                    ingested_at=current.get("ingested_at"))
        metrics[code] = item
    for n in (5, 20):
        amount = clean["turnover_total"]
        prior = amount[1:n+1]
        complete = len(prior) == n and None not in prior
        avg = mean(prior) if complete else None
        metrics["turnover_total"]["vs"+str(n)] = (
            round(100*(amount[0]/avg-1), 2) if avg and amount[0] is not None else None)
    terms = [_spread(t, dates, clean, rows) for t in TERMS]
    title, notes = _diagnosis(metrics, terms)
    return dict(ok=True, date=day, title=title, notes=notes, metrics=metrics, terms=terms,
                fields=[[k, *spec] for k, spec in LIQUIDITY_FIELDS.items()],
                days=dates[:20][::-1], paired=sum(t["value"] is not None for t in terms))


def read_liquidity(con, day, enabled):
    """只使用现有面板连接。一次快照，按复合索引读取有限的历史窗口。"""
    dates = [r[0] for r in con.execute(
        "SELECT DISTINCT trade_date FROM macro_daily WHERE trade_date<=? "
        "ORDER BY trade_date DESC LIMIT 1250", (day,))]
    if not dates:
        return {"ok": False, "date": day}
    rows = {}
    for codes, first in ((RATES, dates[-1]), (METRICS, dates[min(60, len(dates)-1)])):
        codes = [code for code in codes if code in enabled]
        if not codes:
            continue
        sql = ("SELECT code,trade_date,value,as_of,is_stale,source,source_run_id,ingested_at "
               "FROM macro_daily WHERE code IN ("+",".join("?" for _ in codes)+") "
               "AND trade_date BETWEEN ? AND ?")
        for row in con.execute(sql, (*codes, first, day)):
            rows[row["trade_date"], row["code"]] = dict(row)
    return diagnose_liquidity(day, dates, rows)
