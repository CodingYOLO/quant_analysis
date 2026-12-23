"""Bounded, cache-only screener. Reuses the site's conditions without calling screen()."""
from __future__ import annotations

import ast
from functools import lru_cache
import math
from pathlib import Path
import re

import pandas as pd
import pyarrow.parquet as pq

from app.strategy import screener as site
from mcp_server.factor_screen_preview import load_existing_factor_cache
from mcp_server.freshness import observation

TEMPLATE = Path(__file__).resolve().parents[1]/"app/web/templates/screener.html"


@lru_cache(maxsize=1)
def presets():
    # Parse the reviewed button grammar only. Never execute the template's JavaScript.
    text = TEMPLATE.read_text(encoding="utf8")
    names = re.findall(r'id="preset-([a-z0-9_-]+)"', text)
    buttons = re.findall(
        r"""document.getElementById\('preset-([a-z0-9_-]+)'\)\.addEventListener\('click',\s*\(\)\s*=>\s*"""
        r"""applyPreset\((\[[^\]]+\]),\s*'([a-z0-9_]+)'\)""", text)
    result = {}
    for name, literals, order in buttons:
        keys = ast.literal_eval(literals)
        if (not isinstance(keys,list) or not 0 < len(keys) <= 16 or len(set(keys)) != len(keys)
                or set(keys)-site._FACTOR_INDEX.keys() or name in result):
            raise ValueError("Unrecognized preset")
        result[name] = (tuple(keys), order)
    if not result or sorted(names) != sorted(result):
        raise ValueError("Preset definitions have changed")
    return result


def validate(keys, custom, industry, preset):
    if (type(keys) is not list or type(custom) is not list or len(keys)>16 or len(custom)>6
            or not all(type(k) is str and k in site._FACTOR_INDEX for k in keys)
            or len(set(keys)) != len(keys) or type(industry) is not str
            or (industry and (industry != industry.strip() or not re.fullmatch(r"[\w ·.+&（）()/-]{1,40}",industry)))
            or type(preset) is not str or not (keys or custom or preset)):
        raise ValueError("Invalid constraints")
    order = "rps120"
    if preset:
        if keys or preset not in presets():
            raise ValueError("Preset and explicit keys cannot replace each other")
        keys, order = presets()[preset]
    seen = set()
    for item in custom:
        if (type(item) is not dict or set(item)!={"col","op","val"}
                or type(item["col"]) is not str or item["col"] not in site._CUSTOM_COLS
                or type(item["op"]) is not str or item["op"] not in site._CUSTOM_OPS
                or type(item["val"]) not in (float,int) or not -1e12 <= item["val"] <= 1e12):
            raise ValueError("Invalid custom predicate")
        pair = item["col"],item["op"]
        if pair in seen:
            raise ValueError("Repeated predicate")
        seen.add(pair)
    return list(keys), order


def filter_frame(frame, *, keys, custom, industry="", preset=""):
    keys, order = validate(keys, custom, industry, preset)
    definitions = [site._FACTOR_INDEX[k] for k in keys]
    required = {f["col"] for f in definitions+custom} | {order}
    if (not 0 < len(frame) <= 10000 or not frame.columns.is_unique
            or not (required | {"ts_code","industry"}) <= set(frame)
            or not frame.ts_code.is_unique or frame.ts_code.isna().any()):
        raise ValueError("Missing columns or invalid universe")
    subset = frame.loc[frame.industry.eq(industry)] if industry else frame
    if subset.empty:
        raise ValueError("Industry not present in this partition")
    data = subset.copy()
    flags = {f["col"] for f in definitions if f["op"] in ("true","false")}
    full = pd.Series(True,index=data.index)
    for col in sorted(required):
        s = data[col]
        if col in flags:
            if not s.dropna().isin([True,False]).all():
                raise ValueError("Invalid boolean factor")
            data[col] = s.astype("boolean")
        else:
            values = pd.to_numeric(s, errors="coerce").replace([math.inf,-math.inf],None)
            values = values.astype(float)
            if col in {"rps50","rps120"}:
                values = values.where(values.between(0,100))
            data[col] = values
        if not data[col].notna().any():
            raise ValueError("No valid values for requested field")
        full &= data[col].notna()
    # A missing negative flag (e.g. not ST) is never evidence that the flag is false.
    if not full.any():
        raise ValueError("No complete cases for the intersection")
    mask = full.copy()
    funnel = []
    for definition in definitions:
        if definition["op"] not in {"true","false","between","ge","gt","le","lt","eq"}:
            raise ValueError("Unsupported website condition")
        mask &= site._apply_condition(data,definition).fillna(False)
        funnel.append(int(mask.sum()))
    for item in custom:
        mask &= site._apply_customs(data,[item]).fillna(False)
        funnel.append(int(mask.sum()))
    rows = data.loc[mask].sort_values([order,"ts_code"],ascending=[False,True]).head(5)
    return dict(version="v45",keys=keys,custom=custom,preset=preset,industry=industry,
                order=order,scope_rows=len(data),complete_rows=int(full.sum()),funnel=funnel,
                matched=int(mask.sum()),candidates=rows.ts_code.tolist())


def read(cache, now, day, options):
    from app.web.mcp_readonly import _screen_signature
    keys, order = validate(**options)
    if site._FACTOR_TABLE_VERSION != "v45" or cache.is_symlink():
        raise ValueError("Unsupported cache format")
    files = [cache/"factor_table"/f"{day}_v45.parquet", cache/"tushare_daily"/f"{day}.parquet"]
    if any(path.parent.is_symlink() for path in files):
        raise ValueError("Invalid partition")
    signatures = _screen_signature(files)
    for signature,_ in signatures:
        stamp = now.fromtimestamp(signature[3]/1e9,now.tzinfo)
        if stamp > now or stamp.strftime("%Y%m%d%H%M%S") < day+"150000":
            raise ValueError("Unfinished or future partition")
    for path in files:
        with pq.ParquetFile(path) as pf:
            if (not 4000 <= pf.metadata.num_rows <= 10000 or
                    sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) > 96 << 20):
                raise ValueError("Incomplete or oversized universe")
    data, meta = load_existing_factor_cache(cache,as_of_date=now.strftime("%Y%m%d"),required_day=day)
    if (data is None or not meta["daily_cross_checked"] or
            not observation("screen",now=now,required_day=day,
                            actual_day=meta["factor_date"].replace("-",""))["usable"]):
        raise ValueError("v45 and daily do not agree")
    cols = {site._FACTOR_INDEX[k]["col"] for k in keys} | {order} | {c["col"] for c in options["custom"]}
    extra = sorted(cols-set(data))
    if extra:
        with pq.ParquetFile(files[0]) as pf:
            if (not set(extra) <= set(pf.schema_arrow.names) or
                    sum(pf.metadata.row_group(i).total_byte_size for i in range(pf.num_row_groups)) > 96<<20):
                raise ValueError("Invalid projection")
            part = pf.read(columns=["ts_code",*extra],use_threads=False).to_pandas()
        if not part.ts_code.equals(data.ts_code):
            raise ValueError("Partition changed")
        data[extra] = part[extra]
    from app.strategy.realtime_hub import _is_a_stock
    if not all(type(code) is str and re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)",code)
               and _is_a_stock(code) for code in data.ts_code):
        raise ValueError("Invalid security universe")
    result = filter_frame(data,**options)
    if _screen_signature(files) != signatures:
        raise ValueError("Input changed during scan")
    return dict(result, generated_at=meta["modified_at_shanghai"], factor_rows=len(data))


def dictionary():
    """Non-financial schema for the two MCP clients, no observations or account data."""
    from html import unescape
    buttons = dict(re.findall(r'id="preset-([a-z0-9_-]+)"[^>]*>(.*?)</button>',
                              TEMPLATE.read_text(encoding="utf8"),re.S))
    return dict(keys={k:f["label"] for k,f in site._FACTOR_INDEX.items()},
                fields={f["col"]:f["label"] for f in site.CUSTOM_FIELDS},
                presets={k:dict(label=unescape(re.sub("<[^>]*>","",buttons[k])).strip(),keys=list(keys),order=order)
                         for k,(keys,order) in presets().items()})
