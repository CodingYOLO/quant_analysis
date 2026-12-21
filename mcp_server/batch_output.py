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
        if item["available"] is True and tick_evidence(now, quote)["usable"] and _number(quote.get("pct_chg")):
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
    enabled = scopes & {"research", "concept", "flow"}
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
             and generated <= now and generated.astimezone(SHANGHAI).strftime("%Y%m%d") >= day
             and evidence["category"] == "screen" and evidence["state"] == "closed"
             and evidence["usable"] is True and info["factor_version"] == "v45"
             and "rows" not in info)
    local = now.astimezone(SHANGHAI)
    today = local.strftime("%Y%m%d")
    _require(type(body["trade_day_confirmed"]) is bool)
    if body["trade_day_confirmed"] and local.hour >= 15:
        _require(day == today)
    else:
        _require(day < today)
    total, complete, matched = [info["coverage"][k] for k in ("factor_rows","complete_rows","factor_matches")]
    _require(all(type(n) is int for n in (total,complete,matched)) and 0 <= matched <= complete <= total)
    return dict(base, available=True, factor_date=actual, generated_at=generated.isoformat(),
                time_basis="File modification time, closed daily factors only",
                checked_at=local.isoformat(timespec="seconds"),
                factor_rows=total, complete_rows=complete, count=matched)
