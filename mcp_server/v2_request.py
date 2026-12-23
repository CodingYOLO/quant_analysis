"""Fixed request paths, reviewed scopes and query grammar shared by both ends."""
import re
from urllib.parse import urlencode


def _require(ok):
    if not ok:
        raise ValueError("Invalid V2 request")


STUDIES = {"periods":"v2_periods","chips":"v2_chips","flows":"v2_flows"}
SCOPES = frozenset(STUDIES.values()) | {"v2_screen","v2_volume","v2_tail","v2_rotation"}
NAME = re.compile("[a-zA-Z][a-zA-Z0-9_]{0,63}")
BASE = "/api/mcp/v2/"
SOURCE = "astock-agent cached research v2"


def criteria(keys, filters, industry, preset):
    _require(type(keys) is list and len(keys)<=16 and all(type(k) is str and NAME.fullmatch(k) for k in keys)
             and len(keys)==len(set(keys)) and type(filters) is list and len(filters)<=6
             and type(preset) is str and (not preset or (not keys and re.fullmatch("[a-z0-9_-]{1,40}",preset)))
             and (keys or filters or preset) and type(industry) is str
             and industry.strip()==industry and re.fullmatch(r"[\w ·.+&（）()/-]{0,40}",industry))
    custom = []
    for raw in filters:
        _require(type(raw) is str and len(raw)<=92)
        parts = raw.split(":")
        _require(len(parts)==3 and NAME.fullmatch(parts[0]) and parts[1] in {"ge","gt","le","lt","eq"}
                 and re.fullmatch(r"-?[0-9]{1,13}(?:\.[0-9]{1,8})?",parts[2]))
        val = float(parts[2])
        _require(abs(val)<=1e12 and not any((x["col"],x["op"])==tuple(parts[:2]) for x in custom))
        custom.append(dict(col=parts[0],op=parts[1],val=val))
    return dict(keys=keys,custom=custom,industry=industry,preset=preset)


def request(kind, args):
    if kind=="scan":
        criteria(**args)
        required={"v2_screen","screen_count","screen_candidates"}
    elif kind=="study":
        code,parts=args["code"],args["parts"]
        _require(set(args)=={"code","parts"} and type(code) is str and re.fullmatch(r"[0-9]{6}\.(?:SH|SZ|BJ)",code)
                 and type(parts) is list and 1<=len(parts)<=3 and all(type(p) is str and p in STUDIES for p in parts)
                 and len(parts)==len(set(parts)))
        required={STUDIES[p] for p in parts}
        if "periods" in parts:
            required.add("daily_indicators")
    elif kind=="rotation":
        _require(not args)
        required={"v2_rotation","close_industry"}
    elif kind=="tail":
        _require(not args)
        required={"v2_tail","close_industry","close_flow"}
    else:
        _require(kind=="volume" and not args)
        required={"v2_volume","last_breadth"}
    query=urlencode(args, doseq=True)
    _require(len(query)<2048)
    return required, BASE+kind+("?"+query if query else "")
