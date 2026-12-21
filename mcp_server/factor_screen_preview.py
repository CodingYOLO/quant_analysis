"""Read-only, bounded research screening over an existing versioned factor cache.

This candidate never calls build_factor_table(), a provider, screen() or a write
endpoint. Results are research observations, not orders or live buy signals.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from app.strategy.screener import _FACTOR_INDEX, _FACTOR_TABLE_VERSION, _apply_condition


_DISPLAY = ("ts_code", "name", "industry", "rps120", "ret5", "ma20", "ma60", "close")


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def load_existing_factor_cache(cache_dir: Path, *, as_of_date: str,
                               selected_keys: list[str] | None = None) -> tuple[pd.DataFrame | None, dict]:
    """Project only needed columns from the latest existing v45 Parquet; no mkdir."""
    try:
        as_of = datetime.strptime(as_of_date, "%Y%m%d").date()
    except ValueError:
        raise ValueError("as_of_date must be YYYYMMDD") from None
    keys = selected_keys or []
    if len(keys) > 6 or len(set(keys)) != len(keys) or any(key not in _FACTOR_INDEX for key in keys):
        raise ValueError("use at most six distinct known factor keys")
    folder = cache_dir / "factor_table"
    candidates = []
    for path in folder.glob(f"*_{_FACTOR_TABLE_VERSION}.parquet"):
        day = path.name.split("_", 1)[0]
        if len(day) == 8 and day.isdigit() and day <= as_of_date:
            candidates.append(path)
    if not candidates:
        return None, {"available": False, "reason": "no existing versioned factor cache"}
    path = max(candidates, key=lambda item: item.name)
    factor_date = datetime.strptime(path.name[:8], "%Y%m%d").date()
    age_days = (as_of - factor_date).days
    if age_days > 7:
        return None, {"available": False, "reason": "factor cache is older than seven calendar days",
                      "factor_date": factor_date.isoformat(), "age_calendar_days": age_days}
    schema = set(pq.ParquetFile(path).schema_arrow.names)
    required = set(_DISPLAY) | {"sector_strong", "low20"}
    required |= {_FACTOR_INDEX[key]["col"] for key in keys}
    missing = sorted(required - schema)
    if missing:
        return None, {"available": False, "reason": "factor cache lacks required columns",
                      "factor_date": factor_date.isoformat(), "missing_columns": missing}
    frame = pd.read_parquet(path, columns=sorted(required))
    return frame, {"available": True, "source": "existing local factor_table Parquet",
                   "factor_date": factor_date.isoformat(), "factor_version": _FACTOR_TABLE_VERSION,
                   "age_calendar_days": age_days, "row_count": len(frame), "cache_hit_only": True}


def screen_factor_frame(
    factor_rows: pd.DataFrame, live_rows: list[dict], *, factor_date: str,
    now_epoch: float, mode: str, selected_keys: list[str] | None = None,
    industry: str = "", members: set[str] | None = None, limit: int = 10,
) -> dict:
    """Apply existing site factor definitions and an explicit pullback preset.

    `mode=factor` is prior-close factor screening. `mode=pullback` joins recent
    Web snapshot prices to yesterday's MA/RPS; never labels a stock a buy.
    """
    keys = selected_keys or []
    if mode not in ("factor", "pullback") or not 1 <= limit <= 10:
        raise ValueError("invalid screen mode or limit")
    if len(keys) > 6 or len(set(keys)) != len(keys) or any(key not in _FACTOR_INDEX for key in keys):
        raise ValueError("use at most six distinct known factor keys")
    if mode == "factor" and not keys:
        raise ValueError("factor mode requires at least one condition")
    if len(industry) > 40 or (members is not None and len(members) > 10000):
        raise ValueError("invalid membership filter")
    if not math.isfinite(now_epoch) or len(live_rows) > 10000:
        raise ValueError("invalid snapshot input")
    if factor_rows is None or factor_rows.empty:
        return {"available": False, "reason": "factor cache has no rows"}
    required = set(_DISPLAY) | {_FACTOR_INDEX[key]["col"] for key in keys}
    if mode == "pullback":
        required |= {"ma20", "ma60", "rps120"}
    missing = sorted(required - set(factor_rows.columns))
    if missing:
        return {"available": False, "reason": "factor cache lacks required columns",
                "missing_columns": missing}
    frame = factor_rows
    mask = pd.Series(True, index=frame.index)
    if industry:
        mask &= frame["industry"].astype(str).eq(industry)
    if members is not None:
        mask &= frame["ts_code"].astype(str).isin(members)
    for key in keys:
        mask &= _apply_condition(frame, _FACTOR_INDEX[key]).fillna(False)
    factor_matches = int(mask.sum())
    live = {}
    for row in live_rows:
        ts, price = _number(row.get("ts")), _number(row.get("price"))
        if ts is not None and price is not None and price > 0 and 0 <= now_epoch - ts <= 300:
            live[str(row.get("ts_code"))] = row
    selected = frame[mask]
    if mode == "factor":
        selected = selected.sort_values("rps120", ascending=False, na_position="last").head(limit)
    else:
        rps_col = pd.to_numeric(selected["rps120"], errors="coerce")
        ma20_col = pd.to_numeric(selected["ma20"], errors="coerce")
        ma60_col = pd.to_numeric(selected["ma60"], errors="coerce")
        selected = selected[(rps_col >= 70) & (ma20_col > 0) & (ma20_col >= ma60_col)]
        selected = selected[~selected["name"].astype(str).str.contains("ST|退", case=False, na=False, regex=True)]
    candidates = []
    for _, row in selected.iterrows():
        code = str(row["ts_code"])
        quote = live.get(code)
        ma20, ma60, rps = (_number(row.get(key)) for key in ("ma20", "ma60", "rps120"))
        price = _number(quote.get("price")) if quote else None
        distance = round((price / ma20 - 1) * 100, 2) if price is not None and ma20 and ma20 > 0 else None
        if mode == "pullback":
            if not quote or distance is None or not -1.5 <= distance <= 3.0:
                continue
        candidates.append({"ts_code": code, "name": str(row.get("name") or ""),
                           "industry": str(row.get("industry") or ""),
                           "rps120": rps, "ret5_pct": _number(row.get("ret5")),
                           "factor_close": _number(row.get("close")),
                           "ma20": ma20, "ma60": ma60,
                           "live_price": price, "live_pct_chg": _number(quote.get("pct_chg")) if quote else None,
                           "quote_time_utc": datetime.fromtimestamp(quote["ts"], timezone.utc).isoformat(timespec="seconds") if quote else None,
                           "distance_to_ma20_pct": distance})
    candidates.sort(key=lambda row: (-(row["rps120"] or -1), row["ts_code"]))
    return {"available": True, "mode": mode, "factor_date": factor_date,
            "factor_version": _FACTOR_TABLE_VERSION,
            "query_time_utc": datetime.fromtimestamp(now_epoch, timezone.utc).isoformat(timespec="seconds"),
            "filters": [dict(_FACTOR_INDEX[key]) for key in keys],
            "industry": industry or None, "members_filter": members is not None,
            "coverage": {"factor_rows": len(frame), "factor_matches": factor_matches,
                         "recent_snapshot_rows": len(live),
                         "candidate_count": factor_matches if mode == "factor" else len(candidates)},
            "record_count": min(limit, len(candidates)), "rows": candidates[:limit],
            "caliber": ("factor columns are from the existing prior-close v45 table; "
                        "live price is from a Web snapshot no older than five minutes; "
                        "pullback uses website near-MA20 band [-1.5%, +3%], RPS120>=70 and MA20>=MA60"),
            "notice": "Research watchlist only; verify quote source, support, invalidation and risk before any decision."}
