"""Website side of the private v45 pool. Operates only on a verified V2 partition."""
from collections import defaultdict
from hashlib import sha256
import json
import math

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
import pandas as pd

from mcp_server import v3_pool_contract as wire
from mcp_server.v2_request import _require


class Plan:
    """A data-only plan constructed after authentication, never supplied by the client."""
    def __init__(self, args, screen):
        self.args = args
        self.inputs, self.options = wire.options(args)
        self.site = screen.site
        self.keys, default = (screen.validate(**self.options)
                              if any(self.options[k] for k in ("keys","custom","preset")) else ([], "rps120"))
        self.order = args["sort_by"] or default
        _require(set(args["fields"]) <= self.site._CUSTOM_COLS and
                 (not args["sort_by"] or self.order in self.site._CUSTOM_COLS))
        self.defs = [self.site._FACTOR_INDEX[k] for k in self.keys] + self.options["custom"]
        self.metrics = list(dict.fromkeys([*wire.BASE, self.order, *args["fields"]]))
        self.columns = set(self.metrics) | {f["col"] for f in self.defs}

    def evaluate(self, frame, signatures, day):
        _require(frame.columns.is_unique and frame.ts_code.is_unique and frame.index.is_unique
                 and self.columns <= set(frame))
        aliases = defaultdict(set)
        for code, name in zip(frame.ts_code, frame.name):
            aliases[code].add(code)
            aliases[code[:6]].add(code)
            if isinstance(name,str) and wire.TEXT.fullmatch(name):
                try:
                    aliases[wire.norm(name)].add(code)
                except ValueError:
                    continue
        def resolve(token):
            found = aliases[token]
            return next(iter(found)) if len(found)==1 else "ambiguous" if found else "absent"

        resolved = [resolve(t) for t in self.inputs]
        codes = set(resolved)-{"ambiguous","absent"}
        data = frame.loc[frame.ts_code.isin(codes)].copy()
        _require(len(data) == len(codes))
        flags = {f["col"] for f in self.defs if f["op"] in ("true","false")}
        for col in self.columns:
            if col in flags:
                _require(data[col].dropna().isin([True,False]).all())
                data[col] = data[col].astype("boolean")
            else:
                s = pd.to_numeric(data[col],errors="coerce").astype(float)
                s = s.where(s.abs() <= 1e16)
                if col in ("rps50","rps120"):
                    s = s.where(s.between(0,100))
                if col in ("ma20","ma60","close"):
                    s = s.where(s>0)
                data[col] = s
        # v45 materializes some comparisons on missing inputs as False. Reuse the
        # site's predicate on valid observations and preserve an unknown MA as such.
        for flag, average in (("above_ma20","ma20"),("above_ma60","ma60")):
            if flag in flags:
                data.loc[data[average].isna(),flag] = pd.NA
        masks = []
        for i,rule in enumerate(self.defs):
            _require(rule["op"] in {"true","false","between","ge","gt","le","lt","eq"})
            result = (self.site._apply_condition(data,rule) if i<len(self.keys)
                      else self.site._apply_customs(data,[rule]))
            masks.append(result.fillna(False))

        rows = []
        for idx,row in data.iterrows():
            def value(k):
                v = row[k]
                if pd.isna(v):
                    return None
                if k in flags:
                    return bool(v)
                _require(math.isfinite(v))
                return float(v)

            values = [value(f["col"]) for f in self.defs]
            states = "".join("?" if val is None else "1" if mask.at[idx] else "0"
                             for val,mask in zip(values,masks))
            name = row["name"] if isinstance(row["name"],str) and wire.TEXT.fullmatch(row["name"]) else ""
            industry = row["industry"] if isinstance(row["industry"],str) else ""
            rows.append([row["ts_code"],name,industry,[value(k) for k in self.metrics],values,states])
        revision = sha256(repr(signatures).encode()).hexdigest()[:24]
        result = dict(keys=self.keys, columns=self.metrics, order=self.order, resolved=resolved,
                      revision=revision,request_id=wire.fingerprint(self.args,day,revision),rows=rows)
        _require(len(json.dumps(result,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()) < 63000)
        return result


def mount(router, read, run, permitted):
    # The fixed URI avoids a watchlist in access logs. Never log the selection header.
    @router.get("/v3/pool")
    async def pool(request: Request):
        if not wire.GRANTS <= permitted():
            raise HTTPException(403,"Scope disabled")
        values = request.headers.getlist(wire.HEADER)
        if request.scope["query_string"] or len(values)!=1:
            raise HTTPException(422,"Expected a single selection")
        try:
            args = wire.decode(values[0])
        except (ValueError,TypeError,KeyError,RecursionError):
            raise HTTPException(422,"Invalid selection") from None
        result = await read(run,"pool",args,wire.GRANTS)
        if not wire.GRANTS <= permitted():
            raise HTTPException(403,"Scope changed")
        return JSONResponse(result,headers={"Cache-Control":"private, no-store"})
