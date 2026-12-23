"""Shared private-universe grammar. No providers, filesystem, credentials or pandas."""
import base64
from datetime import datetime
from hashlib import sha256
import json
import math
import re
import unicodedata

from mcp_server import v2_request as v2
from mcp_server.v2_request import _require

PATH = "/api/mcp/v3/pool"
HEADER = "X-AStock-Selection"
GRANTS = frozenset({"v3_pool", "screen_candidates", "screen_count", "v2_screen"})
DEFAULTS = {"symbols": [], "fields": [], "sort_by": "", "ascending": False, "limit": 20, "cursor": ""}
BASE = ("close", "ma20", "ma60", "rps120", "ret5")
CODE = re.compile(r"[0-9]{6}\.(?:SH|SZ|BJ)")
TEXT = re.compile(r"[\u3400-\u9fffA-Za-z0-9* ·&()+\-ⅡⅢ]{1,20}")
MAX_POOL = 100


def norm(value):
    _require(type(value) is str and len(value) <= 30)
    t = unicodedata.normalize("NFKC", value).strip().upper()
    prefix = re.fullmatch(r"(SH|SZ|BJ)[. ]?([0-9]{6})", t)
    if prefix:
        return prefix[2]+"."+prefix[1]
    _require(CODE.fullmatch(t) or TEXT.fullmatch(t) and
             (re.fullmatch("[0-9]{6}", t) or re.search(r"[\u3400-\u9fff]", t)))
    return t


def options(args):
    _require(type(args) is dict and set(args) == set(DEFAULTS) | {"keys","filters","preset","industry"})
    _require(type(args["symbols"]) is list and 1 <= len(args["symbols"]) <= MAX_POOL)
    inputs = list(map(norm, args["symbols"]))
    fields = args["fields"]
    _require(type(fields) is list and len(fields) <= 8 and
             all(type(s) is str and v2.NAME.fullmatch(s) for s in fields) and len(set(fields)) == len(fields))
    _require(type(args["sort_by"]) is str and (not args["sort_by"] or v2.NAME.fullmatch(args["sort_by"]))
             and type(args["ascending"]) is bool and type(args["limit"]) is int and 1 <= args["limit"] <= MAX_POOL
             and type(args["cursor"]) is str and re.fullmatch(r"(?:[1-9][0-9]?\.[a-f0-9]{24})?", args["cursor"]))
    # In a bounded list comparison, no conditions means show the set, never the full market.
    blank = (args["keys"], args["filters"], args["preset"]) == ([], [], "")
    if blank:
        industry = args["industry"]
        _require(type(industry) is str and industry.strip()==industry
                 and re.fullmatch(r"[\w ·.+&（）()/-]{0,40}",industry))
        opts = dict(keys=[], custom=[], industry=industry, preset="")
    else:
        opts = v2.criteria(args["keys"], args["filters"], args["industry"], args["preset"])
    return inputs, opts


def encode(args):
    options(args)
    data = json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    wire = base64.urlsafe_b64encode(data).decode()
    _require(len(wire) <= 6144)
    return wire


def decode(wire):
    _require(type(wire) is str and 0 < len(wire) <= 6144)
    args = json.loads(base64.b64decode(wire, altchars=b"-_", validate=True).decode())
    _require(encode(args) == wire)
    return args


def fingerprint(args, day, revision):
    base = dict(args, cursor="", limit=20)
    return sha256((encode(base)+day+revision).encode()).hexdigest()[:24]


def numeric(value):
    return value is None or type(value) in (int, float) and math.isfinite(value) and abs(value) <= 1e16


def project(body, args, now, schema):
    """Reconcile inputs, evidence, completeness, rank and page, never proxy unknown columns."""
    from mcp_server.batch_output import _checked_day
    from mcp_server.freshness import observation
    from mcp_server.p0_preview import SHANGHAI, market_state
    day = _checked_day(body, now).strftime("%Y%m%d")
    stamp = datetime.fromisoformat(body["generated_at"])
    checked = now.astimezone(SHANGHAI)
    _require(body["kind"] == "pool" and body["required"] == sorted(GRANTS)
             and body["source"] == v2.SOURCE and body["live"] is False and body["data_kind"] == "REAL"
             and day == body["actual_day"] and stamp.utcoffset() == checked.utcoffset()
             and day+"150000" <= stamp.strftime("%Y%m%d%H%M%S")
             and stamp <= datetime.fromisoformat(body["query_time"])
             and observation("screen", now=checked, required_day=day, actual_day=day)["usable"])
    research = summarize(body["result"], args, schema, day)
    return dict(data_kind="REAL",source="Web v45 closed daily cache",live=False,
                trade_date=body["trade_date"],checked_at=checked.isoformat(),
                generated_at=stamp.isoformat(),market_state=market_state(checked,body["today_open"])["market_state"],
                **research)


def summarize(data, args, schema, day):
    """Also used for offline historical replay. Makes no claims about the current trading day."""
    from statistics import median
    from mcp_server.batch_output import _name, symbols_for
    from mcp_server.v2_contract import _selection
    inputs, opts = options(args)
    preset = schema["presets"].get(opts["preset"])
    keys = preset["keys"] if preset else opts["keys"]
    order = args["sort_by"] or (preset["order"] if preset else "rps120")
    cols = list(dict.fromkeys([*BASE,order,*args["fields"]]))
    labels = [*keys,*args["filters"]]
    _require(set(keys) <= schema["keys"].keys() and
             {f["col"] for f in opts["custom"]} | set(args["fields"]) <= schema["fields"].keys()
             and (not args["sort_by"] or order in schema["fields"])
             and data["keys"] == keys and data["columns"] == cols and data["order"] == order
             and type(data["factor_rows"]) is int and 4000 <= data["factor_rows"] <= 10000
             and re.fullmatch("[a-f0-9]{24}",data["revision"]))
    tag = fingerprint(args,day,data["revision"])
    _require(data["request_id"] == tag and (not args["cursor"] or args["cursor"].endswith("."+tag)))
    resolved = data["resolved"]
    _require(type(resolved) is list and len(resolved) == len(inputs) and type(data["rows"]) is list)
    members, duplicates, unknown = {}, [], []
    for i,(query,code) in enumerate(zip(inputs,resolved),1):
        if code in ("ambiguous","absent"):
            unknown.append(dict(position=i,input=query,reason=code))
            continue
        _require(type(code) is str and CODE.fullmatch(code))
        if code.startswith("302"):
            _require(code.endswith(".SZ") and data.get("listed_gem_verified") is True)
        else:
            _require(symbols_for([code],set())==[code])
        if code in members:
            duplicates.append(dict(position=i,code=code))
        members.setdefault(code,[]).append(query)
    _require(len(members) == len(data["rows"]))
    decisions, ordered, seen, sample = [], [], set(), []
    funnel = [0]*len(labels)
    for raw in data["rows"]:
        code,name,industry,metrics,values,states = raw
        _require(code in members and code not in seen and type(states) is str and
                 len(states)==len(values)==len(labels) and set(states)<=set("01?")
                 and type(values) is list and type(metrics) is list and len(metrics)==len(cols)
                 and all(numeric(x) for x in metrics) and type(name) is str
                 and (not name or TEXT.fullmatch(name)))
        seen.add(code)
        for token in members[code]:
            _require(token in (code,code[:6]) or (name and token == norm(name)))
        if industry:
            _name(industry)
        else:
            _require(industry=="")
        for j,(val,state) in enumerate(zip(values,states)):
            _require((numeric(val) or j<len(keys) and type(val) is bool) and (val is None)==(state=="?"))
        fields = dict(zip(cols,metrics))
        _require(fields["close"] is not None and fields["close"]>0 and
                 (fields["rps120"] is None or 0<=fields["rps120"]<=100))
        gaps = [key for key,s in zip(labels,states) if s=="?"]
        failed = [key for key,s in zip(labels,states) if s=="0"]
        if fields[order] is None:
            gaps.append("sort:"+order)
        if opts["industry"] and industry != opts["industry"]:
            state = "outside_industry" if industry else "industry_unknown"
        elif gaps:
            state = "incomplete"
        else:
            state = "rejected" if failed else "matched"
            for i,flag in enumerate(states):
                if flag!="1":
                    break
                funnel[i]+=1
        if state in ("incomplete","rejected","matched"):
            sample.append(fields)
        if state=="matched":
            ordered.append(dict(code=code,name=name,industry=industry,metrics=fields,
                                evidence=dict(zip(labels,values))))
        else:
            decisions.append(dict(code=code,name=name,industry=industry,status=state,failed=failed,missing=gaps,
                                  evidence={k:v for k,v in zip(labels,values) if k in failed}))
    direction = 1 if args["ascending"] else -1
    ordered.sort(key=lambda r:(direction*r["metrics"][order], r["code"]))
    for i,row in enumerate(ordered,1):
        row["rank"] = i
        m = row["metrics"]
        for n in ("ma20","ma60"):
            m["distance_"+n+"_pct"] = round((m["close"]/m[n]-1)*100,3) if m[n] and m[n]>0 else None
    scope = len(members)-sum(d["status"] in ("outside_industry","industry_unknown") for d in decisions)
    complete = len(ordered)+sum(d["status"]=="rejected" for d in decisions)
    selection = (_selection(scope,complete,keys,args["filters"],funnel) if labels and scope else
                 dict(missing=scope-complete,coverage_pct=round(complete*100/scope,2) if scope else None,
                      rejected=complete-len(ordered),steps=[]))
    start = int(args["cursor"].split(".")[0]) if args["cursor"] else 0
    _require(not start or start<len(ordered))
    end = start+args["limit"]
    page = ordered[start:end]
    comparison = {}
    for col in cols:
        valid = [m[col] for m in sample if m[col] is not None]
        comparison[col] = dict(n=len(valid),median=median(valid) if valid else None)
    # Use all eligible members, independent of filtering, pagination or display order.
    for row in page:
        values = row["metrics"]
        strength, short, medium = values["rps120"], values["ret5"], values.get("ret20")
        row["comparison"] = dict(
            missing=[col for col in cols if values[col] is None],
            rps120_vs_pool_median=round(strength-comparison["rps120"]["median"],3) if strength is not None else None,
            ret5_vs_pool_median_pp=round(short-comparison["ret5"]["median"],3) if short is not None else None,
            opposite_5d_20d=short*medium<0 if short is not None and medium is not None else None,
            above_both_ma=values["close"]>max(values["ma20"],values["ma60"])
                if values["ma20"] and values["ma60"] else None)
    return dict(available=bool(complete),pool_before_filters=comparison,
                input_count=len(inputs),unique_resolved=len(members),duplicates=duplicates,unresolved=unknown,
                factor_rows=data["factor_rows"],scope_rows=scope,complete_rows=complete,matched=len(ordered),
                industry=opts["industry"],preset=opts["preset"],order=order,ascending=args["ascending"],
                conditions={k:schema["keys"][k] for k in keys},filters=args["filters"],selection=selection,
                candidates=page,decisions=decisions if start==0 else [],
                next_cursor=f"{end}.{tag}" if end<len(ordered) else "",
                units={k:schema["fields"].get(k,k) for k in cols} | {"close":"元/股","ma20":"元/股","ma60":"元/股",
                     "distance_ma20_pct":"%","distance_ma60_pct":"%","rps120":"全市场相对强度分"},
                note="仅限请求池。中位数按行业限制后、筛选前的逐列有效样本。5日与20日窗口重叠，方向差异不是独立验证。"
                     "排序同分按代码。未找到不等于淘汰。缺失不得视作零。按因子分区日期，"
                     "非实时。各公司财报期可能不同。证据取网站原条件对应的值。后续页不重复淘汰记录。")
