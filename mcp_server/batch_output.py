"""Rebuild approved fields from the existing read-only API. No credentials or I/O."""
from datetime import datetime
import math
import re
from statistics import median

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
    valid = [row for row in rows if row["available"]]
    times = [datetime.fromisoformat(row["as_of"]) for row in valid]
    skew = (max(times)-min(times)).total_seconds() if times else None
    comparison = dict(available=n >= 2 and skew <= 10, time_spread_seconds=skew,
                      excluded=[r["symbol"] for r in rows if not r["available"]],
                      note="同段有效行情时间差不超过十秒才比较。只代表本次证券样本，ETF 为基金价格。")
    if comparison["available"]:
        ranked = sorted(valid, key=lambda r: -r["pct_chg"])
        midpoint = median(r["pct_chg"] for r in valid)
        comparison.update(by_change=[r["symbol"] for r in ranked],
                          median_pct=round(midpoint, 4),
                          vs_median_pp={r["symbol"]:round(r["pct_chg"]-midpoint, 4) for r in valid},
                          positive=sum(r["pct_chg"]>0 for r in valid),
                          spread_pp=round(ranked[0]["pct_chg"]-ranked[-1]["pct_chg"], 4))
    funds = [row for row in valid if row["symbol"] in ETF_CODES]
    if ETF_CODES.intersection(codes):
        # Never mix stock and ETF medians or align stale fund prices to an index close.
        ft = [datetime.fromisoformat(r["as_of"]) for r in funds]
        delta = (max(ft)-min(ft)).total_seconds() if ft else None
        etf = dict(valid=len(ft),requested=len(ETF_CODES.intersection(codes)),skew_seconds=delta,
                   available=len(ft)>=2 and delta<=10,
                   note="仅本次有效基金市场价格涨跌幅。不是跟踪指数、净值、份额或申赎。")
        if etf["available"]:
            ordered = sorted(funds,key=lambda x:(-x["pct_chg"],x["symbol"]))
            middle = median(r["pct_chg"] for r in funds)
            etf.update(by_change=[r["symbol"] for r in ordered],
                       vs_fund_median_pp={r["symbol"]:round(r["pct_chg"]-middle,4) for r in funds},
                       spread_pp=round(ordered[0]["pct_chg"]-ordered[-1]["pct_chg"],4))
        result["etf_comparison"]=etf
    return dict(result, rows=rows, included=n, requested=len(rows), available=bool(n),
                comparison=comparison,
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
            seen = set()
            for row in values:
                name, n = row[group], row["n"]
                _require(isinstance(name, str) and re.fullmatch(r"[\w ·.+&（）()/-]{1,40}", name)
                         and name not in seen and type(n) is int and 0 < n <= 10000
                         and _number(row["avg_pct"]) and row["avg_pct"] > -100)
                seen.add(name)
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
            else:
                values = [abs(r["net_yi"]) for r in outputs]
                _require(values == sorted(values, reverse=True))
        if "flow" in enabled:
            inflow = "concept_active_flow" if group == "concept" else "industry_active_inflow"
            _require(not {r[group] for r in fields[inflow]} &
                     {r[group] for r in fields[group+"_active_outflow"]})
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
                factor_rows=total, complete_rows=complete, count=matched,
                incomplete_rows=total-complete,
                match_percent_of_complete=round(100*matched/complete, 3) if complete else None,
                coverage_percent=round(100*complete/total, 3),
                interpretation="命中率分母为条件完整样本。前五按筛选排序截取，不代表全部命中或行业归属。")


def breadth_metrics(result):
    if not result.get("available"):
        return result
    n = result["included"]
    _require(type(n) is int and n > 0 and all(type(result[k]) is int and result[k] >= 0
             for k in ("up","down","flat")) and result["up"]+result["down"]+result["flat"] == n)
    return dict(result, net_advances=result["up"] - result["down"],
                up_percent=round(result["up"] * 100 / n, 2),
                down_percent=round(result["down"] * 100 / n, 2),
                net_participation_pp=round((result["up"]-result["down"])*100/n, 2),
                down_per_up=round(result["down"]/result["up"], 2) if result["up"] else None,
                denominator="上涨、下跌与平盘合计，仅限网站有效样本")


def industry_context(market, sectors):
    """Compare two validated projections. Never join raw rows or unrelated sessions."""
    _require(market["trade_date"] == sectors["trade_date"] and market["live"] == sectors["live"]
             and market["market_state"] == sectors["market_state"] and sectors["available"]
             and sectors["ordering"] == "strongest")
    if market["live"]:
        sample = sectors["sampled_at"]
        skew = datetime.fromisoformat(sample).timestamp() - market["sample_at_epoch"]
        _require(abs(skew) <= 10)
    else:
        sample = sectors["as_of"]
        _require(sample == market["as_of"])
        skew = 0
    rows = sectors["rankings"].get("industry_strength", [])
    change = sectors.get("rotation")
    moves = {item["industry"]:item for k in ("increases","decreases") for item in change[k]} if change else {}
    if not market["live"]:
        _require(sum(r["n"] for r in rows) <= market["included"] and
                 (not change or change["pairs"] <= market["included"]))
    out = []
    for row in rows:
        n = row["n"]
        # A ratio rounded to six decimal places must still describe a whole number of stocks.
        advances = round(row["up_ratio"] * n)
        _require(abs(row["up_ratio"] - advances/n) <= .00000051)
        edge = 100*(advances/n - market["up"]/market["included"])
        item = dict(row, up=advances, up_percent=round(100*advances/n,2),
                    vs_market_percentage_points=round(edge,2), majority_up=2*advances>n)
        hit = moves.get(row["industry"])
        if hit:
            _require(hit["n"] <= n)
            item["tail_change_yi"] = hit["delta_yi"]
            item["tail_end_yi"] = hit["end_yi"]
            item["tail_n"] = hit["n"]
            item["tail_sample_percent"] = round(100*hit["n"]/n, 2)
            item["tail_direction"] = ("净额增加" if hit["delta_yi"]>0 else "净额减少")
            item["tail_balance"] = ("期末净流入" if hit["end_yi"]>0 else
                                    "期末净流出" if hit["end_yi"]<0 else "期末持平")
        out.append(item)
    _require(out or change)
    participation = dict(
        positive_without_majority=[r["industry"] for r in out if r["avg_pct"] > 0 and not r["majority_up"]],
        positive_but_tail_negative=[r["industry"] for r in out if r["avg_pct"] > 0 and
                                    "tail_end_yi" in r and r["tail_end_yi"]<0],
        positive_with_majority=[r["industry"] for r in out if r["avg_pct"]>0 and r["majority_up"]],
        tail_matched=sum("tail_n" in r for r in out),
        sample="只在等权涨幅前列比较，缺失资金不能确认为中性。未过半含恰好一半。")
    return dict(available=True, source=sectors["source"], sampled_at=sample,
                participation=participation,
                snapshot_difference_seconds=round(skew,3), leaders=out,
                majority_advancing_groups=sum(r["majority_up"] for r in out),
                ranked_groups_shown=len(out), tail_estimates=change,
                note="按行业等权涨跌幅前五。up 为组内上涨数，n 为有效样本。相对大盘按上涨比例相差的百分点。"
                     "当均涨幅为正但上涨未过半时仍有内部分化。不能据此确认指数贡献。"
                     "尾盘仅对同名上榜行业列出主动净额变化和期末估算，单位亿元。缺席不等于零，"
                     "净额改善仍可能为负，双时点无法证明持续性或机构意图。")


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
    result["structure"] = daily_structure(result)
    return result


def daily_structure(result):
    """Only compare fields in this approved projection. No fetches or implicit scopes."""
    summary = {"as_of": result["trade_date"], "adjustment": "none"}
    bars = result.get("bars")
    if bars:
        last = bars[-1]["close"]
        low = min(row["low"] for row in bars[:-1])
        high = max(row["high"] for row in bars[:-1])
        summary.update(prior9_high=high, prior9_low=low,
                       prior9_from=bars[0]["period_end"], prior9_through=bars[-2]["period_end"],
                       close_position="above" if last > high else "below" if last < low else "inside",
                       low_to_close_pct=round(100*(last/low-1), 3),
                       high_to_close_pct=round(100*(last/high-1), 3),
                       change_5_sessions_pct=round(100*(last/bars[-6]["close"]-1), 3),
                       reference="前九个完整日高低点剔除当日。用作短期观察边界，不能当作周月支撑压力。")
    indicators = result.get("indicators")
    if indicators:
        ma = indicators["ma"]
        macd = indicators["macd_12_26_9"]
        kdj = indicators["kdj_9_3_3"]
        _require(all(v > 0 for v in ma.values()))
        _require(abs(macd["hist"]-2*(macd["dif"]-macd["dea"])) <= .00026)
        _require(abs(kdj["j"]-(3*kdj["k"]-2*kdj["d"])) <= .00031)
        def side(a,b):
            return "above" if a>b else "below" if a<b else "equal"
        summary.update(ma5_vs_20=side(ma["ma5"],ma["ma20"]),
                       ma20_vs_60=side(ma["ma20"],ma["ma60"]),
                       dif_vs_dea=side(macd["dif"],macd["dea"]), k_vs_d=side(kdj["k"],kdj["d"]),
                       note="均线与动量可能相反。单期无法断言刚发生交叉或背离。")
        if bars:
            for n in (5,10):
                _require(abs(math.fsum(b["close"] for b in bars[-n:])/n - ma[f"ma{n}"]) <= .00011)
            band = indicators["boll_20_2"]
            summary.update(ma5_ma10_verified=True,
                           close_vs_ma_pct={k:round(100*(last/v-1),3) for k,v in ma.items()},
                           boll_position="above" if last>band["upper"] else
                                         "below" if last<band["lower"] else "inside")
    return summary


def snapshot(body, symbol, now):
    """Only the fields of one previously supported site quote. Never infer a second tick."""
    from datetime import timezone
    from mcp_server.freshness import session_evidence

    source = "existing Web in-memory realtime snapshot"
    _require(body["data_kind"] == "REAL" and body["source"] == source and body["symbol"] == symbol
             and symbols_for([symbol], set()) == [symbol] and type(body["available"]) is bool)
    received = datetime.fromisoformat(body["observed_at_utc"])
    _require(0 <= (now - received).total_seconds() <= 30)
    result = dict(data_kind="REAL", source=source, symbol=symbol, available=body["available"],
                  observed_at_utc=received.astimezone(timezone.utc).isoformat(timespec="seconds"),
                  session=session_evidence(now, None), live=False,
                  source_note="网站内存快照，逐股来源未核明，可能含备用源。时间接近不证明当前开市。")
    if not body["available"]:
        return dict(result, notice="本次快照未覆盖该股票，未用其他来源补数。")
    raw = body["quote"]
    _require(type(raw) is dict)
    quote = {k:raw[k] for k in ("price","prev_close","pct_chg","open","high","low","vol","amount","ts")
             if _number(raw.get(k))}
    if isinstance(raw.get("name"), str) and re.fullmatch(r"[\w ·.*+&（）()-]{1,32}", raw["name"]):
        quote["name"] = raw["name"]
    ts = quote.get("ts")
    stamp = datetime.fromtimestamp(ts, SHANGHAI) if ts and 1577836800 <= ts <= now.timestamp() else None
    local = now.astimezone(SHANGHAI)
    evidence = tick_evidence(now, quote)
    recent = bool(stamp and evidence["usable"] and stamp.date() == local.date())
    result.update(quote=quote, time_evidence=evidence, recent_within_5m=recent,
                  snapshot_age_seconds=int(now.timestamp()-ts) if stamp else None,
                  quote_time_utc=stamp.astimezone(timezone.utc).isoformat() if stamp else None,
                  quote_time_shanghai=stamp.isoformat() if stamp else None,
                  units=dict(price="CNY/share", pct_chg="%", vol="upstream raw units", amount="upstream raw units"))
    def unavailable(reason):
        return dict(result, analysis=dict(available=False, reason=reason), notice=reason)
    if not recent:
        return unavailable("缺有效价格、昨收、同日时戳或快照超过五分钟，仅供辨认数据缺口。")
    phase = market_state(stamp,None)["clock_phase"]
    if (stamp.weekday() >= 5 or phase not in ("continuous_am","continuous_pm")
            or phase != result["session"]["clock_phase"]):
        return unavailable("仅在同一连续交易时段计算快照指标，休市和竞价不推断当下走势。")
    if (quote.get("vol",0) <= 0 or any(quote.get(k,0) <= 0 for k in ("open","high","low"))):
        return unavailable("缺少当日有效成交或完整开高低数据。")
    price, prev, opening, high, low = [quote[k] for k in ("price","prev_close","open","high","low")]
    if not low <= min(price, opening) <= max(price, opening) <= high:
        return unavailable("开盘、最新价与日内高低区间矛盾。")
    if "pct_chg" in quote and abs((price/prev - 1)*100 - quote["pct_chg"]) > .02:
        return unavailable("现价、昨收与网站涨跌幅不一致。")
    values = dict(gap_pct=100*(opening/prev-1), since_open_pct=100*(price/opening-1),
                  amplitude_pct=100*(high-low)/prev, drawdown_from_high_pct=100*(price/high-1))
    if high > low:
        values["range_position_pct"] = 100*(price-low)/(high-low)
    _require(all(_number(x) for x in values.values()))
    result["analysis"] = dict(available=True, provisional=True, unit="%",
                              **{k:round(x,4) for k,x in values.items()},
                              above_previous_close=price > prev, above_open=price > opening,
                              at_day_high=price == high, at_day_low=price == low,
                              positive_but_below_open=price > prev and price < opening,
                              negative_but_above_open=price < prev and price > opening,
                              range_position_pct_defined=high > low,
                              method="开盘缺口、振幅以昨收为基准。开盘以来按开盘价计算。回撤以最高价为基准，回落为负。区间位置从低到高为 0 至 100。")
    result["notice"] = "仅按本次快照计算。缺少时序、成交方向与逐股来源证据，不据此判断持续走势、资金流或交易信号。"
    return result
