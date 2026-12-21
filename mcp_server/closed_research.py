"""Website-only, bounded projections of an already completed session. No provider."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import json
import math
from pathlib import Path

from mcp_server.batch_policy import CLOSE_SECTORS
from mcp_server.close_breadth import SHANGHAI, read_close, _fingerprint
from mcp_server.factor_screen_preview import cached_session
from mcp_server.research_preview import scoped_rankings


def _require(ok):
    if not ok:
        raise ValueError("Unverified research partition")


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def _version(path, size):
    _require(not path.parent.is_symlink())
    return (*_fingerprint(path, size), path.stat().st_ctime_ns)


def _members(cache, day, cutoff):
    """Only the existing week, captured by the sample time. Never load the hub."""
    import pyarrow.parquet as pq

    path = cache / "ths_concept_members" / day.strftime("%GW%V.parquet")
    before = _version(path, 2 << 20)
    written = datetime.fromtimestamp(path.stat().st_mtime, SHANGHAI)
    _require(written.isocalendar()[:2] == day.isocalendar()[:2] and written <= cutoff)
    groups = defaultdict(set)
    with pq.ParquetFile(path) as pf:
        _require(0 < pf.metadata.num_rows <= 450000)
        for batch in pf.iter_batches(16384, columns=["concept_name", "member_code"], use_threads=False):
            data = batch.to_pydict()
            for key, code in zip(data["concept_name"], data["member_code"]):
                _require(isinstance(key, str) and 0 < len(key) <= 40 and
                         isinstance(code, str) and len(code) == 9)
                groups[key].add(code)
            _require(len(groups) <= 5000)
    _require(_version(path, 2 << 20) == before)
    return groups, written.isoformat(timespec="seconds")


def _rotation(folder, day, rows, sample):
    """Use the SAME members for both observations. The archived net is an estimate."""
    from app.strategy.realtime_fund import sector_flow_delta

    path = folder / f"base_{day}.json"
    version = _version(path, 4 << 20)
    base = json.loads(path.read_bytes())
    at = datetime.strptime(day + base["at"], "%Y%m%d%H:%M:%S").replace(tzinfo=SHANGHAI)
    written = datetime.fromtimestamp(path.stat().st_mtime, SHANGHAI)
    _require(at.strftime("%H:%M:%S") == base["at"] and "14:25" <= base["at"][:5] < "14:45"
             and at <= written <= sample and _version(path, 4 << 20) == version)
    _require(isinstance(base["data"], dict) and len(base["data"]) <= 20000)
    pairs = defaultdict(list)
    for row in rows:
        name = row["industry"]
        values = base["data"].get(row["ts_code"])
        if (not isinstance(name, str) or not name or row["base_at"] != base["at"] or not isinstance(values, list)
                or len(values) != 3 or not all(_finite(v) for v in values) or values[0] <= 0
                or not _finite(row["net_day_yi"]) or not _finite(row["tail_net_yi"])):
            continue
        start, end = values[1], row["net_day_yi"]
        if not math.isclose(end-start, row["tail_net_yi"], abs_tol=.000051, rel_tol=0):
            continue
        pairs[name].append((start, end))
    old, current = {}, []
    for name, values in pairs.items():
        if len(values) >= 3:
            old[name] = round(math.fsum(v[0] for v in values), 2)
            current.append(dict(industry=name, net_yi=round(math.fsum(v[1] for v in values), 2),
                                n=len(values)))
    _require(bool(current))
    change = sector_flow_delta(current, old)
    # Rank gains and losses separately. Do not include implied zero flows.
    def top(sign):
        selected = (r for r in change if sign*r["net_delta"] > 0)
        ranked = sorted(selected, key=lambda r: (-sign*r["net_delta"], r["industry"]))
        return [dict(industry=r["industry"], n=r["n"], start_yi=old[r["industry"]],
                     end_yi=r["net_yi"], delta_yi=r["net_delta"]) for r in ranked[:5]]
    return dict(base_at=at.isoformat(), pairs=sum(r["n"] for r in current),
                groups=len(current), increases=top(1), decreases=top(-1))


def read_research(cache: Path, scopes, *, now, mock=False):
    """Return either market totals OR sector statistics. Dates are never caller input."""
    import pyarrow.parquet as pq
    from mcp_server.freshness import observation

    _require(now.utcoffset() is not None and (scopes == {"last_breadth"} or
             (scopes <= CLOSE_SECTORS | {"weakest"} and bool(scopes & {"close_industry", "close_concept"})
              and ("close_flow" not in scopes or "close_industry" in scopes))))
    now = now.astimezone(SHANGHAI)
    opened, day = cached_session(cache, now)
    _require(type(opened) is bool and day)
    end = datetime.strptime(day, "%Y%m%d").replace(hour=23, minute=59, second=59, microsecond=999999,
                                                  tzinfo=SHANGHAI)
    _require(end.date() <= now.date())
    folder = cache / "tail_archive"
    tail = folder / f"tail_{day}.parquet"
    board = folder / f"board_{day}.json"

    def signature():
        return _version(tail, 8 << 20), _version(board, 1 << 20)

    before = signature()
    close = read_close(cache, now=min(end, now), mock=mock)
    _require(observation("daily", now=now, required_day=day,
                         actual_day=close["trade_date"].replace("-", ""))["usable"])
    sample = datetime.fromisoformat(close["trade_date"] + "T" + close["as_of"]).replace(tzinfo=SHANGHAI)
    result = dict(data_kind=close["data_kind"], source="Web closed session v1", live=False,
                  trade_date=close["trade_date"], required_day=day, as_of=sample.isoformat(),
                  query_time=now.isoformat(timespec="seconds"), today_open=opened, scopes=sorted(scopes))
    if scopes == {"last_breadth"}:
        result["archive"] = close
    else:
        want_flow = "close_flow" in scopes
        with pq.ParquetFile(tail) as pf:
            cols = ["ts_code", "pct_chg"]
            if "close_industry" in scopes:
                cols.append("industry")
            flow_fields = ["base_at", "net_day_yi", "tail_net_yi"]
            if want_flow and set(flow_fields) <= set(pf.schema.names):
                cols.extend(flow_fields)
            rows = pf.read(columns=cols, use_threads=False).to_pylist()
        _require(len(rows) == close["total"])
        imap = ({r["ts_code"]: r["industry"] for r in rows if isinstance(r.get("industry"), str)
                 and r["industry"]} if "close_industry" in scopes else None)
        concepts = None
        if "close_concept" in scopes:
            try:
                concepts, result["concept_cache_at"] = _members(cache, end, sample)
            except (KeyError, TypeError, OSError, ValueError):
                result["concept_cache_at"] = None
        ranks = scoped_rankings(rows, imap, concepts, now_epoch=sample.timestamp(), weakest="weakest" in scopes)
        result["rankings"] = {key: ranks.get(key, []) for key in ("industry_strength", "concept_strength")
                              if "close_" + key.split("_")[0] in scopes}
        if want_flow:
            try:
                result["rotation"] = _rotation(folder, day, rows, sample)
            except (KeyError, TypeError, OSError, ValueError):
                result["rotation"] = None
    _require(before == signature() and cached_session(cache, now) == (opened, day))
    return result
