"""Additional closed-session summaries. No default grants, URLs or free-form filters."""
from datetime import datetime
import math
import re
from urllib.parse import urlencode

from mcp_server import v2_request
from mcp_server.v2_request import _require
from mcp_server.freshness import observation

PARTS = {p: "ctx_" + p for p in ("indices", "themes", "valuation", "seats", "quality")}
SCOPES = v2_request.SCOPES | frozenset(PARTS.values())
BENCHMARKS = {"000001.SH": "上证指数", "399001.SZ": "深证成指", "399006.SZ": "创业板指"}
NOTES = {
    "indices": "TuShare 指数日线。收盘与 MA20 单位点，1/5/20 日涨跌幅单位 %。仅列通过核验的指数，不能代表全市场。",
    "themes": "TuShare 同花顺概念。五日同代码同名有效样本，按当日净额降序取前五，净额单位亿元，涨幅单位 %。概念重叠，不能相加或推断成分普涨、盘中路径。",
    "valuation": "TuShare daily_basic 与日线同股核价。正 PE_TTM、正 PB 各自取中位数（倍），分母不同。缺失和非正值剔除，不代表市值加权估值。",
    "seats": "TuShare 龙虎榜机构专用席位，按网站汇总净额方向计证券数。剔除多原因、疑似重复及不完整记录，可能含多日异动。不能外推全市场或机构持仓。",
    "quality": "网站 v45 收盘截面。户数截止日不超过45天且环比减少至少3%，成长条件为本期扣非盈利且扣非同比至少20%。不同公司的披露时点可不同，未逐股核实公告日，不可回测或推断当日建仓。",
}


def request(kind, args):
    if kind != "context":
        return v2_request.request(kind, args)
    _require(type(args) is dict and set(args) == {"parts"})
    parts = args["parts"]
    _require(type(parts) is list and 1 <= len(parts) <= len(PARTS)
             and all(type(p) is str and p in PARTS for p in parts)
             and len(parts) == len(set(parts)))
    required = {"last_breadth"} | {PARTS[p] for p in parts}
    if "quality" in parts:
        required.add("screen_count")
    return required, v2_request.BASE + "context?" + urlencode(args, doseq=True)


def visible(active):
    return [p for p in PARTS if request("context", {"parts": [p]})[0] <= active]


def _counts(row, names, maximum=10000):
    vals = {k: row[k] for k in names.split()}
    _require(all(type(n) is int and 0 <= n <= maximum for n in vals.values()))
    return vals


def _numbers(row, names):
    vals = {k: row[k] for k in names.split()}
    _require(all(type(x) in (float, int) and math.isfinite(x) and abs(x) < 1e8 for x in vals.values()))
    return vals


def _dates(days, length, day):
    _require(type(days) is list and len(days) == length and days[-1] == day)
    parsed = [datetime.strptime(d, "%Y%m%d") for d in days]
    _require(all(t.weekday() < 5 and t.strftime("%Y%m%d") == d for t, d in zip(parsed, days))
             and sorted(set(parsed)) == parsed and (parsed[-1] - parsed[0]).days <= length * 3 + 10)
    return days


def _project(part, row, day):
    if part == "indices":
        values = row["series"]
        _require(type(values) is dict and values and values.keys() <= BENCHMARKS.keys())
        series = {}
        for k, raw in values.items():
            item = _numbers(raw, "close ma20 pct1 pct5 pct20")
            _require(item["close"] > 0 and item["ma20"] > 0
                     and all(-100 < item[n] < 1000 for n in ("pct1", "pct5", "pct20")))
            series[k] = dict(item, name=BENCHMARKS[k])
        return dict(series=series, missing=sorted(BENCHMARKS.keys() - series.keys()),
                    days=_dates(row["days"], 21, day))
    if part == "themes":
        counts = _counts(row, "total matched up inflow up_and_inflow")
        n, a, b, c = (counts[k] for k in ("matched", "up", "inflow", "up_and_inflow"))
        _require(50 <= n <= counts["total"] and c <= min(a, b) and a + b - c <= n)
        leaders = []
        _require(type(row["leaders"]) is list and len(row["leaders"]) == 5)
        for r in row["leaders"]:
            f = _numbers(r, "pct1 pct5 net_yi net5_yi")
            i = _counts(r, "prior_rank positive_days companies")
            _require(1 <= i["prior_rank"] <= n and i["positive_days"] <= 5 and i["companies"] >= 5
                     and -100 < f["pct1"] < 100 and -100 < f["pct5"] < 1000
                     and (not leaders or leaders[-1]["net_yi"] >= f["net_yi"]))
            _require(type(r["theme"]) is str and re.fullmatch(r"[\w ·.+&（）()/-]{1,40}", r["theme"]))
            leaders.append(dict(f, **i, theme=r["theme"]))
        _require(len({x["theme"] for x in leaders}) == len({x["prior_rank"] for x in leaders}) == 5)
        return dict(counts, leaders=leaders, days=_dates(row["days"], 5, day))
    if part == "valuation":
        counts = _counts(row, "total pe_n pb_n below_book")
        values = _numbers(row, "median_pe_ttm median_pb")
        _require(counts["total"] >= 4000 and min(values.values()) > 0
                 and 0 < counts["pe_n"] <= counts["total"]
                 and 0 < counts["pb_n"] <= counts["total"] and counts["below_book"] <= counts["pb_n"])
        return dict(counts, **values)
    if part == "seats":
        counts = _counts(row, "with_seats excluded positive negative flat")
        _require(counts["with_seats"] > counts["excluded"] and
                 sum(counts[k] for k in ("positive", "negative", "flat", "excluded")) == counts["with_seats"])
        return counts
    _require(part == "quality")
    counts = _counts(row, "total holder_valid recent shrinking growth_valid growing comparable both")
    _require(4000 <= counts["total"] and counts["both"] <= counts["shrinking"] <= counts["recent"]
             <= counts["holder_valid"] <= counts["total"] and counts["both"] <= counts["growing"]
             <= counts["growth_valid"] <= counts["total"] and counts["both"] <= counts["comparable"]
             <= min(counts["recent"], counts["growth_valid"]) and counts["comparable"] > 0)
    return counts


def project(data, args, day, checked, stamp):
    parts = {}
    _require(type(data) is dict and set(data) == set(args["parts"]))
    stamps = []
    for p, row in data.items():
        if row["available"] is False:
            parts[p] = dict(available=False, reason="当日缓存、连续样本或字段校验不通过，不能用旧值填补。")
            continue
        _require(row["available"] is True)
        at = datetime.fromisoformat(row["partition_at"])
        category = {"seats": "lhb", "themes": "daily_flow", "quality": "screen"}.get(p, "daily")
        _require(at.utcoffset() == checked.utcoffset() and at.strftime("%Y%m%d%H%M%S") >= day+"150000"
                 and observation(category, now=checked, required_day=day, actual_day=day,
                                 stamp=at.timestamp())["usable"])
        stamps.append(at)
        parts[p] = dict(_project(p, row, day), available=True, partition_at=at.isoformat(), note=NOTES[p])
    _require(stamps and max(stamps) == stamp)
    return parts
