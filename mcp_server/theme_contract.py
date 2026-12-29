"""Shared, opt-in research extension. No website imports on either desktop client."""
from datetime import datetime
import math
import re
from urllib.parse import urlencode

from mcp_server.p0_preview import SHANGHAI, market_state

TOOL = "research_live_themes"
BASE = frozenset({"research", "theme_focus"})
DETAIL = BASE | {"theme_stocks", "quotes", "screen_count", "screen_candidates"}
SCOPES = frozenset({"theme_focus", "theme_stocks"})
LABEL = re.compile(r"[\w ·+&（）()\-./%、ⅡⅢⅣⅤⅥ]{1,40}")
CODE = re.compile(r"(?:(?:600|601|603|605|688|689)[0-9]{3}\.SH|"
                  r"(?:000|001|002|003|300|301)[0-9]{3}\.SZ|(?:4|8|920)[0-9]+\.BJ)")
STAGES = ("待积累", "观察", "初步异动", "扩散", "加速", "分歧", "再走强", "回落")


def require(ok):
    if not ok:
        raise ValueError("Invalid theme snapshot or request")


def label(v):
    return type(v) is str and v == v.strip() and bool(LABEL.fullmatch(v))


def selection(args):
    options = dict(theme="", industry="", order="strength", with_stocks=False)
    require(type(args) is dict and args.keys() <= options.keys())
    options.update(args)
    require(all(options[k] == "" or label(options[k]) for k in ("theme", "industry"))
            and options["order"] in ("strength", "gain") and type(options["with_stocks"]) is bool)
    return options


def required(args):
    return DETAIL if args["with_stocks"] else BASE


def path(args):
    opts = selection(args)
    return "/api/mcp/research?" + urlencode(dict(scope="theme_focus", theme=opts["theme"],
        industry=opts["industry"], order=opts["order"], stocks=int(opts["with_stocks"])))


def _number(x, lo=-100, hi=10000):
    return type(x) in (int, float) and math.isfinite(x) and lo <= x <= hi


def _int(x, lo, hi):
    return type(x) is int and lo <= x <= hi


def _stock(s, category, stamp, now, phase, factor_day):
    from mcp_server.batch_output import symbols_for
    keys = {"name", "code", "price", "pct", "ma20", "rps", "ts"}
    require(type(s) is dict and set(s) == (keys | {"low"} if category == "retests" else keys))
    require(label(s["name"]) and symbols_for([s["code"]], set()) == [s["code"]]
            and _number(s["price"], .0001, 1e6) and _number(s["pct"])
            and _number(s["ts"], now.timestamp()-300, stamp)
            and market_state(datetime.fromtimestamp(s["ts"], SHANGHAI), True)["market_state"] == phase)
    if s["ma20"] is not None or s["rps"] is not None:
        require(factor_day and _number(s["ma20"], .0001, 1e6) and _number(s["rps"], 0, 100))
    if category == "leaders":
        require(s["pct"] > 0)
    else:
        require(s["ma20"] is not None and s["rps"] >= 70 and s["price"] >= s["ma20"])
    if category == "retests":
        require(_number(s["low"], .98*s["ma20"]-.0001, 1.01*s["ma20"]+.0001)
                and s["low"] * 1.005 <= s["price"] <= 1.03*s["ma20"]+.0001)


def project(body, args, now):
    """Validate and rebuild the permitted subset only. No rows from unapproved detail."""
    from mcp_server.batch_output import _recent
    out = _recent(body, now, "Web Mushuju L1 only")
    stamp = body["sample_at_epoch"]
    require(body["live"] is True and selection(body["selection"]) == selection(args)
            and _number(stamp, now.timestamp()-15, now.timestamp()))
    moment = datetime.fromtimestamp(stamp, SHANGHAI)
    phase = out["market_state"]
    require(market_state(moment, True)["market_state"] == phase)
    m = body["focus"]
    require(set(m) == {"week","maps","factor_day","factor_at","eligible","total","rows","oldest","newest","sample"})
    require(m["week"] == moment.strftime("%GW%V") and _int(m["eligible"], 0, 5000)
            and _int(m["total"], m["eligible"], 5000) and _int(m["sample"], 5, 10000)
            and _number(m["oldest"], now.timestamp()-300, stamp)
            and _number(m["newest"], max(m["oldest"], now.timestamp()-15), stamp))
    require(market_state(datetime.fromtimestamp(m["oldest"], SHANGHAI), True)["market_state"] == phase)
    require(type(m["maps"]) is dict and m["maps"] and m["maps"].keys() <= {
        "ths_concept_members", "ths_concept_members_wide", "concept_members_wide"})
    for v in m["maps"].values():
        dt = datetime.fromisoformat(v).astimezone(SHANGHAI)
        require(dt.strftime("%GW%V") == m["week"] and dt <= moment and dt.isoformat() == v)
    if m["factor_day"] is not None:
        d = datetime.strptime(m["factor_day"], "%Y%m%d").date()
        at = datetime.fromisoformat(m["factor_at"]).astimezone(SHANGHAI)
        require(0 < (moment.date()-d).days <= 31 and at <= moment and at.isoformat() == m["factor_at"]
                and at.strftime("%Y%m%d%H%M") >= m["factor_day"]+"1500")
    else:
        require(m["factor_at"] is None and not args["industry"])
    rows = m["rows"]
    require(type(rows) is list and len(rows) <= min(m["eligible"], 1 if args["theme"] else 5))
    rank = "rank" if args["order"] == "strength" else "gain_rank"
    seen = set()
    for i, r in enumerate(rows):
        with_detail = args["with_stocks"] and i == 0
        keys = set("theme mapped n up hot limit_n limits avg median rest ref ref_n paired_avg excess rank gain_rank related stage windows".split())
        require(set(r) == (keys | {"stocks"} if with_detail else keys))
        require(label(r["theme"]) and r["theme"] not in seen and
                (not args["theme"] or args["theme"] == r["theme"]))
        seen.add(r["theme"])
        n = r["n"]
        require(_int(n, 5, m["sample"]) and _int(r["mapped"], n, 10000) and n >= .7*r["mapped"]
                and _int(r["up"],0,n) and _int(r["hot"],0,r["up"]) and _int(r["limit_n"],0,n))
        require(_int(r["limits"],0,min(r["up"],r["limit_n"])) if r["limit_n"] else r["limits"] is None)
        require(all(_number(r[k]) for k in ("avg","median","rest")) and r["avg"] >= r["rest"])
        require(_int(r["ref_n"],0,n))
        if r["ref_n"] >= max(5, .7*n):
            require(m["factor_day"] and _number(r["ref"]) and _number(r["paired_avg"])
                    and _number(r["excess"],-10100,10100)
                    and abs(r["paired_avg"]-r["ref"]-r["excess"]) < .0002
                    and (r["ref_n"] != n or r["paired_avg"] == r["avg"]))
        else:
            require(r["excess"] is None and r["ref"] is None and r["paired_avg"] is None)
        require(all(_int(r[k],1,m["eligible"]) for k in ("rank","gain_rank"))
                and (not i or rows[i-1][rank] < r[rank]))
        require(type(r["related"]) is list and len(r["related"]) <= 3 and all(map(label,r["related"])))
        w = r["windows"]
        require(type(w) is dict and w.keys() <= {"5","15","30"} and r["stage"] in STAGES
                and (r["stage"] == "待积累") == ("5" not in w))
        for minutes, v in w.items():
            span = int(minutes)*60
            require(set(v) == {"n","seconds","change","breadth","strength"} and _int(v["n"],max(5, math.ceil(n*.9)),n)
                    and _number(v["seconds"],span,span+50) and _number(v["breadth"],-100,100)
                    and _number(v["change"],-10100,10100) and _number(v["strength"],-10100,10100)
                    and market_state(datetime.fromtimestamp(stamp-v["seconds"], SHANGHAI), True)["market_state"] == phase)
        if with_detail:
            require(set(r["stocks"]) == {"leaders","core","retests"})
            for key, stocks in r["stocks"].items():
                require(type(stocks) is list and len(stocks) <= (1 if key == "core" else 2))
                for s in stocks:
                    _stock(s,key,stamp,now,phase,m["factor_day"])
    return dict(out, sampled_at=moment.isoformat(), selection=args, available=bool(rows), **m,
                note="同周已知概念映射，非完整成分保证。有效至少5家且覆盖≥70%。强度按中位数与去前三均涨的较低值，"
                     "gain_rank为独立均涨排名。行业超额按ref_n只同样本均涨paired_avg减所属行业加权基准ref。行业筛选仅比较交集。"
                     "涨幅为%，变化为百分点（change均涨、strength强度、breadth上涨比例），涨停按有上限价的样本。股票价格和前收MA20单位元，ts为Unix秒。"
                     "股票仅首题材，回踩是盘中观察，未确认缩量。无连续窗口不推断轮动，不含资金。")
