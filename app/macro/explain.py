"""讲解模块（2026-08-02 用户定档：**讲解不是结论**）。

设计约束（违反即模块失败）：
· 结论型（"今天偏松·可以积极些"）会让用户跳过数据看结论·手感永远建立不起来——禁止；
· 讲解型（"X 处于什么位置 + 这个位置在传导链条上意味着什么"）是教用户怎么读——唯一允许的形态；
· 摘要只放页面**底部**（用户先自己读一遍数据形成判断·讲解做校正而非替代）；
· 回看模式同样可生成（输入是该日 point-in-time 行·回看 20240924 这类关键日是最高效的学习方式）。

功能：
  read_liquidity  同日融资分层与股票市场对照，纯计算，不送模型
  score_breakdown  「为什么是 64?」——纯数学拆解·不用 LLM
  daily_explain    「零基础课堂」——同次生成分主题讲解，禁词和结构校验
  (卡片级「这是什么」在 registry.EXPLAIN·静态·也不用 LLM)
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from math import isfinite
from statistics import mean, median

from app.macro.registry import LIQUIDITY_FIELDS, REPO_EXTRA

from app.macro import store

logger = logging.getLogger(__name__)

# 用户点名的禁用词（出现任何一个都不保存）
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
# ② 零基础课堂。按面板日期生成，正文与确定性读数分开。
# ──────────────────────────────────────────────

# 每个主题只读现有传导面板的白名单投影，禁止把新增的定盘配对列交给模型。
_LESSON_VERSION = "macro-class-1"
_TOPICS = {
    "bank": (("fdr007", "shibor_3m", "turnover_total"),
             "银行借钱便宜，股市就会热吗？讲清抵押品、短借成本、谁有需求。"
             "存款类机构用利率债作质押的七天回购定盘与三个月无担保拆借报价不能直接作差判断分层。"),
    "credit": (("margin_balance", "margin_buy_ratio"),
               "融资买入占比提高，欠款会变多吗？解释借新、还旧和分母变化。"
               "余额为三所，比例为三所融资买入额除以沪深成交额。均滞后，禁止推断面板日借款。"),
    "market": (("turnover_total", "adv_dec_ratio", "median_ret"),
               "放量，为什么仍会有很多股票下跌？从一笔成交讲到上涨范围。"
               "沪深成交金额不含北交所，涨跌家数比和涨跌幅中位数是全市场各自有效样本。"),
    "fx": (("usdcnh", "turnover_total"),
           "汇率怎么影响一笔跨境投资？美元兑离岸人民币升高表示换一美元需要更多离岸人民币。"
           "用未做汇率保护的美元投资者举例，不推断实际跨境流向。"),
}

_SYSTEM = """给第一次接触金融的读者上小课。只用所给面板日可见资料，每个主题单独成课。
先在心里分清谁向谁借钱、谁承担成本、钱怎么转手，再用生活中的具体人物和动作讲清道理。
仅输出一个 JSON 对象，键严格等于输入中的主题英文键。每个主题都按以下格式回答：
{"steps":["生活中的具体类比，准确点明它对应哪个量","回到真实参与者，结合实际方向解释谁的成本或行为可能变化，为什么"],
"counter":"换一个条件，同样的起点为何会导致不同结果。融资反例必须明确比较新借和偿还"}
网站另行展示读数和验证标尺。涨跌家数比的分界是一，不能用正负来判断，中位数才看正负。
银行借钱不会直接转入股市。不要暗示借款是股票成交增加的必要条件。融资买入占比与欠款变化不可互推。
题目是假设，不代表当天事件。先按数据回答实际方向，再讲假设。每句不超过六十个汉字。类比、反例用假如或可能明确标出。解释新词，句子说完整，不用行话、交易指令、评级或涨跌预测。
数值由页面单独排版，正文用中文简称，不写阿拉伯数字、英文代码、日期、Markdown 或标题。
比较只看给定变化，缺失不填零。不同归属日分别讲，五期差不能当作连续变化。成交额不能说明净流入。
区分观察和假说，不把同步当成因果，不补新闻、历史规律、身份或未提供的现象。"""


def _lesson_facts(day: str) -> dict:
    """与网页共用同一套日期、来源和固定端点校验，不向模型发送曲线、原始行或提示性评分。"""
    allowed = {c for codes, _ in _TOPICS.values() for c in codes} - set(REPO_EXTRA)
    enabled = {m["code"] for m in store.get_meta()} & allowed
    with store._conn() as con:
        con.execute("BEGIN")
        panel = read_liquidity(con, day, enabled)
    return {c: dict(as_of=r["as_of"], value=r["value"], change=r["delta"]["5"])
            for c, r in panel.get("metrics", {}).items()
            if c in enabled and r["value"] is not None}


def _questions(facts):
    # 每课必须有主指标。其余指标允许缺项。
    return {name: topic for name, (codes, topic) in _TOPICS.items() if codes[0] in facts}


def _build_llm_input(d: str, facts=None) -> str:
    facts = _lesson_facts(d) if facts is None else facts
    questions = _questions(facts)
    data = {}
    for key in questions:
        for code in _TOPICS[key][0]:
            label, unit, diff_unit, *_ = LIQUIDITY_FIELDS[code]
            r = facts.get(code)
            if not r:
                data[label] = "缺失"
                continue
            change = r["change"]
            data[label] = {"归属日": r["as_of"], "读数": f"{r['value']}{unit}",
                           "较五个面板日前": "缺失" if change is None else f"{change:+g}{diff_unit}"}
    return json.dumps({"面板日": d, "主题": questions, "读数": data}, ensure_ascii=False)


def _lesson_anchors(key, facts):
    """读数、关键条件和验证标尺由网站给出。涨跌家数比看 1，中位数看 0。"""
    def change(code, name):
        delta = facts.get(code, {}).get("change")
        if delta is None:
            return name + "缺少可比读数"
        return name + ("升高" if delta > 0 else "降低" if delta < 0 else "持平")

    if key == "market":
        ratio = facts.get("adv_dec_ratio", {}).get("value")
        median = facts.get("median_ret", {}).get("value")
        breadth = ("涨跌家数比缺测" if ratio is None else "上涨家数更多" if ratio > 1 else
                   "下跌家数更多" if ratio < 1 else "涨跌家数相同")
        middle = ("涨跌幅中位数缺测" if median is None else "涨跌幅中位数为正" if median > 0 else
                  "涨跌幅中位数为负" if median < 0 else "涨跌幅中位数为零")
        return ("与五期前比，" + change("turnover_total", "沪深成交额") + "。本期" + breadth + "，" + middle + "。",
                "同一笔成交既有买方也有卖方。金额只计一次，无法单凭它判断有多少钱新进场。",
                "先把上涨家数除以下跌家数，结果大于 1 才是涨的更多。再看涨跌幅中位数是否高于 0。两项都满足，更支持上涨面较广。")
    if key == "credit":
        return ("按融资数据所属日与五期前比较，" + change("margin_buy_ratio", "融资买入占比") +
                "，" + change("margin_balance", "融资余额") + "。融资数据比面板日滞后一期。",
                "先看借入和偿还之差。只有新借多于偿还，欠款才会增加。买入占比受成交额影响，单凭占比推不出余额。",
                "下次对齐两项的所属日。占比升而余额降，说明相对参与度提高，未还的钱却在减少。两项都升才同时支持参与度和余额上升。")
    if key == "bank":
        return ("与五期前比，" + change("fdr007", "七天回购定盘利率") + "，" +
                change("shibor_3m", "三个月拆借报价") + "。两个期限的借钱条件不同。",
                "假如短期借钱变便宜，银行也未必降低企业的贷款利率。即使贷款更便宜，企业也得有订单才有动力借钱扩产，投资者还得判断利润能否增长。",
                "先看借款成本的变化有没有扩展到其他期限。再对照成交额和上涨范围。二者没有跟上，股市变热的解释就缺少证据。即使跟上，也要排查其他原因。")
    return ("与五期前比，" + change("usdcnh", "换一美元所需的离岸人民币金额") + "。汇率和股票价格分别影响换回的美元金额。",
            "假如提前锁定兑换价格，这笔换汇受眼前汇率波动的影响就会减小。不同投资者的反应也会不同。",
            "把相同的人民币金额分别除以两期汇率。能换回的美元较少，说明换汇环节拖累回报。要判断实际是否有人撤资，还缺跨境交易证据。")


def _ground_lessons(raw, facts):
    """模型只提供类比、机制和假设。忽略模型自带的数值结论及判定规则。"""
    if not isinstance(raw, str) or len(raw) > 8000 or validate_text(raw):
        return None
    try:
        raw = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", raw.strip(), flags=re.I)
        draft = json.loads(raw)
    except (ValueError, AttributeError, RecursionError):
        return None
    if not isinstance(draft, dict) or draft.keys() != _questions(facts).keys():
        return None
    lessons = {}
    for key, item in draft.items():
        if not isinstance(item, dict):
            return None
        steps, counter = item.get("steps"), item.get("counter")
        if not isinstance(steps, list) or len(steps) not in (2, 3) or not isinstance(counter, str):
            return None
        # 只取模型前两步，第三步固定为该题最容易漏掉的条件。
        steps = [re.sub(r"(?i)(?<![A-Za-z0-9])FDR007(?![0-9])", "银行七天回购定盘利率", text)
                 if isinstance(text, str) else text for text in steps[:2]]
        if not all(isinstance(x, str) for x in steps):
            return None
        lines = [*steps, counter]
        if any(not 6 <= len(s.strip()) <= 110 or not re.search(r"[一-鿿]", s)
               or re.search(r"[\d<>#*\x60\n]|买入信号|卖出信号|抄底|追涨|必涨|必跌|建仓|仓位", s)
               or validate_text(s) for s in lines) or len(set(lines)) != len(lines):
            return None
        if key == "market" and any(re.search(r"(家数比|涨跌比).{0,8}(为正|为负|正数|负数|转负|转正)", s) for s in lines):
            return None
        if key == "credit" and not re.search("还[款钱债旧]|偿还|还得|归还", counter):
            counter = "假如融资买入金额没变，沪深成交额减少，占比就会提高。这时若偿还金额超过新借金额，余额反而会下降。"
        read, condition, check = _lesson_anchors(key, facts)
        lessons[key] = dict(read=read, steps=[*steps, condition], counter=counter, check=check)
    return lessons


def daily_explain(date: str, force: bool = False) -> dict:
    """沿用单日缓存。旧稿可阅读，用户主动重讲才替换。"""
    from app.macro.service import resolve_date
    store.init_db()
    requested = date.replace("-", "") if isinstance(date, str) else ""
    if date and (not isinstance(date, str) or not re.fullmatch(r"[0-9]{4}(-?)[0-9]{2}\1[0-9]{2}", date)):
        return {"ok": False, "error": "请选择有效面板日期"}
    try:
        if requested:
            datetime.strptime(requested, "%Y%m%d")
    except ValueError:
        return {"ok": False, "error": "请选择有效面板日期"}
    d = resolve_date(requested)
    if not d or (requested and d > requested):
        return {"ok": False, "error": "所选日期没有可用面板"}
    cached = store.read_summary(d) or {}
    old = cached.get("explain") or ""
    if old and not force:
        return {"ok": True, "date": d, "text": old, "model": cached.get("model", ""), "cached": True}

    facts = _lesson_facts(d)
    questions = _questions(facts)
    if not questions:
        return {"ok": False, "error": "本日缺少有效主指标，仍可阅读原理和做练习。"}
    try:
        raw, model = _call_llm(_build_llm_input(d, facts))
    except Exception:
        logger.warning("[macro] 课堂生成失败，保留原稿")
        return {"ok": False, "error": "讲解服务暂不可用，未改动原稿。"}
    lessons = _ground_lessons(raw, facts)
    if not lessons:
        return {"ok": False, "error": "讲解不完整或超出教学范围，未保存。仍可使用基础课堂。"}
    if facts != _lesson_facts(d):
        return {"ok": False, "error": "生成时面板数据已更新，请刷新后再讲。"}
    text = json.dumps(dict(kind=_LESSON_VERSION, date=d, facts=facts, lessons=lessons),
                      ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    with store._conn() as con:
        con.execute("INSERT INTO macro_summary(trade_date,explain,model) VALUES(?,?,?) "
                    "ON CONFLICT(trade_date) DO UPDATE SET explain=excluded.explain,model=excluded.model",
                    (d, text, model))
    return {"ok": True, "date": d, "text": text, "model": model, "cached": False}


def _call_llm(user_input: str) -> tuple[str, str]:
    from app.llm.client import LLMClient
    client = LLMClient()
    text = client.chat(
        messages=[{"role": "system", "content": _SYSTEM},
                  {"role": "user", "content": user_input}],
        task_type="flash", temperature=0.1, max_tokens=4000,
        extra_body={"thinking": {"type": "disabled"}},
    )
    return (text or "").strip(), getattr(client, "_last_model", "") or "flash"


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
