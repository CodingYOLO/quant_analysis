"""Rebuild approved fields from the existing read-only API. No credentials or I/O."""
from datetime import datetime
import math
import re

from mcp_server.freshness import tick_evidence
from mcp_server.p0_preview import SHANGHAI, market_state

ETF_CODES = frozenset({"510300.SH", "159915.SZ", "588000.SH"})


def _require(condition):
    if not condition:
        raise ValueError("Batch outside reviewed scope or time window")


def _number(x):
    return type(x) in (float, int) and math.isfinite(x)


def _recent(body, now, source):
    day = now.astimezone(SHANGHAI).date().isoformat()
    status = body["status"]
    phase = market_state(now, status["trade_day_confirmed"])["market_state"]
    _require(body["source"] == source and body["data_kind"] == status["data_kind"] == "REAL"
             and body["trade_date"] == day and body["provisional"] is True
             and status["trade_day_confirmed"] is True and status["source"] == "全推"
             and phase in ("continuous_am", "continuous_pm")
             and phase == status["market_state"] == status["clock_phase"]
             and status["feed_running"] is True and status["freshness"] == "live")
    stamp = datetime.fromisoformat(status["fullpush_updated_at_utc"])
    _require(0 <= (now - stamp).total_seconds() <= 15)
    return dict(data_kind="REAL", trade_date=day, market_state=phase, provisional=True,
                source=source, checked_at=now.isoformat(timespec="seconds"))


def symbols_for(codes, scopes):
    codes = [x.strip().upper() for x in codes]
    _require(1 <= len(codes) <= 8 and len(set(codes)) == len(codes))
    for code in codes:
        stock = re.fullmatch(r"(?:(?:600|601|603|605|688|689)[0-9]{3}\.SH|"
                             r"(?:000|001|002|003|300|301)[0-9]{3}\.SZ|(?:4|8|920)[0-9]+\.BJ)", code)
        _require(len(code) == 9 and (stock or ("etf" in scopes and code in ETF_CODES)))
    return codes


def quotes(body, codes, now):
    result = _recent(body, now, "Web L1; merged fallback excluded")
    _require([r["symbol"] for r in body["rows"]] == codes)
    rows = []
    for item in body["rows"]:
        row = dict(symbol=item["symbol"], available=False)
        quote = item["quote"]
        if (item["available"] is True and tick_evidence(now, quote)["usable"]
                and _number(quote.get("pct_chg"))
                and abs(quote["pct_chg"] - 100 * (quote["price"] / quote["prev_close"] - 1)) <= .02):
            stamp = datetime.fromtimestamp(quote["ts"], SHANGHAI)
            if market_state(stamp, True)["market_state"] == result["market_state"]:
                row.update(available=True, price=quote["price"], prev_close=quote["prev_close"],
                           pct_chg=quote["pct_chg"], as_of=stamp.isoformat(),
                           age_seconds=round(now.timestamp()-quote["ts"], 2))
        rows.append(row)
    n = sum(row["available"] for row in rows)
    return dict(result, rows=rows, included=n, requested=len(rows), available=bool(n),
                live=False, units="CNY/share or fund unit, unadjusted, percent",
                note="Read individual snapshot times. Missing or stale symbols stay unavailable.")


def rankings(body, scopes, now):
    result = _recent(body, now, "Web Mushuju L1 only")
    enabled = scopes & {"research", "concept", "flow", "weakest"}
    result["ordering"] = "weakest" if "weakest" in scopes else "strongest"
    _require(body["sector_scopes"] == sorted(enabled) and body["live"] is True)
    sample = body["sample_at_epoch"]
    coverage = body["coverage"]
    oldest, latest = coverage["oldest_epoch"], coverage["latest_epoch"]
    _require(now.timestamp()-300 <= oldest <= latest <= sample <= now.timestamp()
             and now.timestamp()-latest <= 15 and
             market_state(datetime.fromtimestamp(oldest, SHANGHAI), True)["market_state"] == result["market_state"])
    result.update(sampled_at=datetime.fromtimestamp(sample, SHANGHAI).isoformat(),
                  oldest_at=datetime.fromtimestamp(oldest, SHANGHAI).isoformat(),
                  newest_at=datetime.fromtimestamp(latest, SHANGHAI).isoformat(),
                  live=True, history=False, membership_date=None, sector_scopes=sorted(enabled))
    summary = body["research"]
    fields = {}
    for scope, group in (("research", "industry"), ("concept", "concept")):
        if scope not in enabled:
            continue
        keys = [group+"_strength"]
        if "flow" in enabled:
            keys += [group+"_active_outflow",
                     "concept_active_flow" if group == "concept" else "industry_active_inflow"]
        for key in keys:
            values = summary[key]
            _require(type(values) is list and len(values) <= 5)
            outputs = []
            for row in values:
                name, n = row[group], row["n"]
                _require(isinstance(name, str) and re.fullmatch(r"[\w ·.+&（）()/-]{1,40}", name)
                         and type(n) is int and 0 < n <= 10000 and _number(row["avg_pct"]))
                if n < 3:
                    continue
                output = {group:name, "n":n, "avg_pct":row["avg_pct"]}
                if key.endswith("_strength"):
                    for k in ("up_ratio","coverage_ratio"):
                        _require(_number(row[k]) and 0 <= row[k] <= 1)
                        output[k] = row[k]
                else:
                    _require(_number(row["net_yi"]) and
                             (row["net_yi"] < 0 if key.endswith("_outflow") else row["net_yi"] > 0))
                    output["net_yi"] = row["net_yi"]
                outputs.append(output)
            fields[key] = outputs
            if key.endswith("_strength"):
                values = [r["avg_pct"] for r in outputs]
                _require(values == sorted(values, reverse="weakest" not in scopes))
    if "flow" in enabled:
        evidence = summary.get("coverage", {})
        valid, recent = evidence.get("valid_flow_rows"), evidence.get("recent_quote_rows")
        if valid is not None or recent is not None:
            _require(type(valid) is int and type(recent) is int and 0 <= valid <= recent <= 10000)
            result["flow_coverage"] = dict(valid=valid, sampled=recent)
        result["flow_note"] = ("Estimated active net in 100 million CNY assuming 100 shares per lot. "
                               "Use each ranking's sample size. No institutional or continuous-flow inference.")
    return dict(result, available=any(fields.values()), rankings=fields,
                note="Equal-weight percent change. Membership date unknown. Concepts may overlap. Min 3 per group.")


def count(body, now):
    _require(body["data_kind"] == "REAL" and body["source"] == "Web v45 closed daily cache"
             and body["scope"] == "screen" and body["view"] == "count"
             and body["changes"] is False and body["live"] is False)
    stamp = datetime.fromisoformat(body["query_time_shanghai"])
    _require(0 <= (now-stamp).total_seconds() <= 30 and
             stamp.astimezone(SHANGHAI).date() == now.astimezone(SHANGHAI).date())
    base = dict(data_kind="REAL", source="Web v45 closed daily cache", live=False,
                available=False, view="count", changes=False)
    if body["available"] is not True:
        return base
    info, evidence = body["screen"], body["time_evidence"]
    day = body["required_day"]
    actual = datetime.strptime(info["factor_date"], "%Y-%m-%d").strftime("%Y%m%d")
    generated = datetime.fromisoformat(body["generated_at_shanghai"])
    _require(actual == day == evidence["required_day"] == evidence["actual_day"]
             and generated <= now and generated.astimezone(SHANGHAI).strftime("%Y%m%d%H%M%S") >= day+"150000"
             and evidence["category"] == "screen" and evidence["state"] == "closed"
             and evidence["usable"] is True and info["factor_version"] == "v45"
             and "rows" not in info)
    local = now.astimezone(SHANGHAI)
    today = local.strftime("%Y%m%d")
    session = datetime.strptime(day,"%Y%m%d").date()
    _require(session.weekday() < 5 and 0 <= (local.date()-session).days <= 31)
    _require(type(body["trade_day_confirmed"]) is bool)
    if body["trade_day_confirmed"] and local.hour >= 15:
        _require(day == today)
    else:
        _require(day < today)
    total, complete, matched = [info["coverage"][k] for k in ("factor_rows","complete_rows","factor_matches")]
    _require(all(type(n) is int for n in (total,complete,matched))
             and 0 <= matched <= complete <= total and 0 < total <= 10000)
    return dict(base, available=True, factor_date=actual, generated_at=generated.isoformat(),
                time_basis="File modification time, closed daily factors only",
                checked_at=local.isoformat(timespec="seconds"),
                factor_rows=total, complete_rows=complete, count=matched)


def breadth_metrics(result):
    if not result.get("available"):
        return result
    n = result["included"]
    return dict(result, net_advances=result["up"] - result["down"],
                up_percent=round(result["up"] * 100 / n, 2),
                denominator="上涨、下跌与平盘合计，仅限网站有效样本")


def _checked_day(body, now):
    local = now.astimezone(SHANGHAI)
    query = datetime.fromisoformat(body["query_time"])
    _require(query.utcoffset() == local.utcoffset())
    day = datetime.strptime(body["required_day"], "%Y%m%d").date()
    _require(type(body["today_open"]) is bool and day.weekday() < 5
             and 0 <= (local.date()-day).days <= 31
             and (day == local.date()) == (body["today_open"] and local.hour >= 15)
             and query.date() == local.date() and 0 <= (local-query).total_seconds() <= 30
             and body["trade_date"] == day.isoformat())
    return day


def _name(value):
    _require(isinstance(value, str) and re.fullmatch(r"[\w ·.+&（）()/-]{1,40}", value))
    return value


def _rotation(data, sample):
    start = datetime.fromisoformat(data["base_at"])
    groups, pairs = data["groups"], data["pairs"]
    _require(start.utcoffset() == sample.utcoffset() and start.date() == sample.date()
             and "14:25" <= start.strftime("%H:%M") < "14:45"
             and type(groups) is int and type(pairs) is int and 3 <= groups*3 <= pairs <= 10000)
    result = dict(base_at=start.isoformat(), pairs=pairs, groups=groups,
                  note="同一批行业成分在两个时点的主动净额估算差，单位亿元。缺逐笔和逐股时间证据，不能推断机构或连续流向。")
    seen = set()
    matched = 0
    for key, sign in (("increases", 1), ("decreases", -1)):
        rows = data[key]
        _require(type(rows) is list and len(rows) <= 5)
        result[key] = []
        last = math.inf
        for row in rows:
            name, n = _name(row["industry"]), row["n"]
            a, b, delta = row["start_yi"], row["end_yi"], row["delta_yi"]
            _require(name not in seen and type(n) is int and 3 <= n <= pairs
                     and all(_number(x) for x in (a,b,delta)) and 0 < sign*delta <= last
                     and math.isclose(b-a, delta, abs_tol=.000001, rel_tol=0))
            last = sign*delta
            seen.add(name)
            matched += n
            result[key].append(dict(industry=name, n=n, start_yi=a, end_yi=b, delta_yi=delta))
    _require(len(seen) <= groups and matched <= pairs)
    return result


def closed(body, scopes, now):
    from mcp_server.batch_policy import CLOSE_SECTORS
    from mcp_server.close_breadth import project_close

    _require(body["data_kind"] == "REAL" and body["live"] is False
             and body["source"] == "Web closed session v1" and body["scopes"] == sorted(scopes))
    local = now.astimezone(SHANGHAI)
    day = _checked_day(body, local)
    sample = datetime.fromisoformat(body["as_of"])
    _require(sample.utcoffset() == local.utcoffset() and sample.date() == day
             and sample.hour == 15 and sample <= local)
    info = dict(checked_at=local.isoformat(timespec="seconds"), historical=day != local.date())
    if scopes == {"last_breadth"}:
        ceiling = sample.replace(hour=23, minute=59, second=59, microsecond=999999)
        stats = project_close(body["archive"], now=min(ceiling, local))
        _require(stats["as_of"] == sample.isoformat())
        return breadth_metrics(dict(stats, **info))

    _require(scopes <= CLOSE_SECTORS | {"weakest"} and scopes & {"close_industry", "close_concept"}
             and ("close_flow" not in scopes or "close_industry" in scopes))
    output = dict(info, data_kind="REAL", source=body["source"], live=False,
                  trade_date=day.isoformat(), market_state="after_close", as_of=sample.isoformat(),
                  rankings={}, missing=[], official_close=False, membership_date=None,
                  ordering="weakest" if "weakest" in scopes else "strongest",
                  note="按收盘样本等权涨跌幅排序，单位%。每组至少三只。行业覆盖仅相对归档内映射，概念可能重叠。")
    for group in ("industry","concept"):
        scope, key = "close_" + group, group + "_strength"
        if scope not in scopes:
            continue
        rows = body["rankings"][key]
        _require(type(rows) is list and len(rows) <= 5)
        if not rows:
            output["missing"].append(scope)
            continue
        if group == "concept":
            written = datetime.fromisoformat(body["concept_cache_at"])
            _require(written.utcoffset() == local.utcoffset() and written <= sample
                     and written.isocalendar()[:2] == day.isocalendar()[:2])
            output["concept_cache_at"] = written.isoformat()
        seen = set()
        last = math.inf
        sign = -1 if "weakest" in scopes else 1
        output["rankings"][key] = []
        for row in rows:
            name, n, avg = _name(row[group]), row["n"], row["avg_pct"]
            _require(name not in seen and type(n) is int and 3 <= n <= 10000
                     and _number(avg) and -100 < avg and sign*avg <= last)
            seen.add(name)
            last = sign*avg
            up, coverage = row["up_ratio"], row["coverage_ratio"]
            _require(_number(up) and 0 <= up <= 1 and _number(coverage) and 0 < coverage <= 1)
            output["rankings"][key].append({group:name, "n":n, "avg_pct":avg,
                                            "up_ratio":up, "coverage_ratio":coverage})
    if "close_flow" in scopes:
        if body.get("rotation") is None:
            output["missing"].append("close_flow")
        else:
            output["rotation"] = _rotation(body["rotation"], sample)
    output["available"] = bool(output["rankings"] or output.get("rotation"))
    return output


def candidates(body, keys, now, changes=False):
    from mcp_server.v1 import RULES

    _require(body["view"] == "candidates" and body["changes"] is changes and type(changes) is bool
             and 1 <= len(keys) <= len(RULES) and len(set(keys)) == len(keys) and set(keys) <= RULES.keys())
    screen = body.get("screen", {})
    summary = {k:v for k,v in screen.items() if k != "rows"}
    out = count(dict(body, screen=summary, view="count", changes=False), now)
    out.update(view="candidates", changes=changes)
    if not out["available"]:
        return out
    rows = screen["rows"]
    _require(type(rows) is list and type(screen["record_count"]) is int
             and len(rows) == screen["record_count"] == min(5, out["count"]))
    codes = [r["ts_code"] for r in rows]
    _require(not codes or codes == symbols_for(codes, set()))
    labels = [RULES[key] for key in keys]
    out.update(rows=[], rules=labels, combination="AND", ranking="RPS120 降序，同分按代码升序，最多五只")
    local = now.astimezone(SHANGHAI)
    phase = market_state(local, body["trade_day_confirmed"])["market_state"]
    if changes:
        out["reference"] = "前一收盘日未复权 MA20。盘中站上或跌破仅为临时观察，未重算日线指标。"
        out["observed"] = 0
    for row in rows:
        _require(row["matched"] == labels)
        item = dict(ts_code=row["ts_code"])
        out["rows"].append(item)
        if not changes:
            continue
        item["observation"] = {"state":"unknown"}
        obs = row.get("observation") or {}
        if (phase not in ("continuous_am", "continuous_pm") or not body["trade_day_confirmed"]
                or "changes_unavailable" in body or obs.get("state") in (None,"unknown")):
            continue
        stamp = datetime.fromisoformat(obs["quote_at_shanghai"])
        if (stamp.utcoffset() != local.utcoffset() or not 0 <= (local-stamp).total_seconds() <= 300
                or market_state(stamp, True)["market_state"] != phase):
            continue
        _require(obs["state"] in ("reclaimed","crossed_below","above_or_equal","below")
                 and obs["provisional"] is True and type(obs["near_reference"]) is bool)
        item["observation"] = dict(state=obs["state"], near_reference=obs["near_reference"],
                                   provisional=True, quote_at_shanghai=stamp.isoformat())
        out["observed"] += 1
    return out


def daily(body, code, scopes, now):
    _require(scopes and scopes <= {"daily_bars","daily_indicators"} and body["scopes"] == sorted(scopes)
             and body["source"] == "Web Tushare closed daily cache" and body["data_kind"] == "REAL"
             and body["code"] == code and symbols_for([code],set()) == [code] and body["live"] is False
             and body["frequency"] == "D" and body["adjustment"] == "none" and body["sessions"] == 65)
    day = _checked_day(body,now)
    generated = datetime.fromisoformat(body["generated_at"])
    _require(generated.utcoffset() == now.astimezone(SHANGHAI).utcoffset() and generated <= now
             and generated.strftime("%Y%m%d%H%M%S") >= body["required_day"]+"150000")
    result = dict(data_kind="REAL",source=body["source"], code=code, trade_date=day.isoformat(),
                  generated_at=generated.isoformat(),checked_at=now.astimezone(SHANGHAI).isoformat(timespec="seconds"),
                  available=True,live=False,frequency="D",adjustment="none",sessions=65,
                  note="最近已完成交易日，未复权，股价单位元。生成时刻为当日日线文件修改时间。除权可影响比较。")
    if "daily_bars" in scopes:
        bars = body["bars"]
        _require(type(bars) is list and len(bars)==10)
        result["bars"] = []
        previous = None
        for row in bars:
            stamp = datetime.strptime(row["period_end"],"%Y%m%d").date()
            _require(stamp.weekday() < 5 and (previous is None or previous < stamp))
            previous = stamp
            prices = {k:row[k] for k in ("open","high","low","close")}
            _require(all(_number(x) and 0 < prices["low"] <= x <= prices["high"] for x in prices.values()))
            result["bars"].append(dict(prices,period_end=stamp.isoformat()))
        _require(previous == day)
    if "daily_indicators" in scopes:
        result["indicators"] = {}
        for key, fields in (("ma","ma5 ma10 ma20 ma60"),("macd_12_26_9","dif dea hist"),
                            ("boll_20_2","mid upper lower"),("kdj_9_3_3","k d j")):
            values = {f:body["indicators"][key][f] for f in fields.split()}
            _require(all(_number(v) for v in values.values()))
            result["indicators"][key] = values
        bands = result["indicators"]["boll_20_2"]
        _require(bands["lower"] <= bands["mid"] <= bands["upper"]
                 and bands["mid"] == result["indicators"]["ma"]["ma20"])
        result["method"] = "网站日线指标用连续 65 个交易日初始化，递推指标与更长窗口可有差异。布林带为总体标准差。"
    return result
