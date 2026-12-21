"""Read-only, bounded research screening over an existing versioned factor cache.

This candidate never calls build_factor_table(), a provider, screen() or a write
endpoint. Results are research observations, not orders or live buy signals.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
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


def cached_session(cache_dir: Path, now: datetime) -> tuple[bool | None, str | None]:
    """Read bounded existing SSE calendar partitions. Never infer holidays from weekdays."""
    local = now.astimezone(ZoneInfo("Asia/Shanghai"))
    today = local.date()
    day = today.strftime("%Y%m%d")
    # Probe known cache keys only. A directory scan may touch thousands of files.
    folder = cache_dir / "tushare_trade_cal"
    windows = [(15, 15), (30, 0), (7, 0)]
    windows.extend((offset, span - offset) for offset in range(1, 15) for span in (13, 14))
    candidates = [folder / f"{today-timedelta(days=a):%Y%m%d}_{today+timedelta(days=b):%Y%m%d}.parquet"
                  for a, b in windows]
    checked = 0
    for path in candidates:
        if not path.is_file() or path.is_symlink():
            continue
        checked += 1
        if checked > 6:
            break
        try:
            parquet = pq.ParquetFile(path)
            if parquet.metadata.num_rows > 5000:
                continue
            table = parquet.read(columns=["cal_date", "is_open"], use_threads=False).to_pydict()
            days = {str(k): int(v) for k, v in zip(table["cal_date"], table["is_open"])}
        except (OSError, KeyError, TypeError, ValueError):
            continue
        if days.get(day) not in (0, 1):
            continue
        for offset in range(int(local.hour < 15), 32):
            key = (today - timedelta(days=offset)).strftime("%Y%m%d")
            if days.get(key) not in (0, 1):
                break
            if days[key] == 1:
                return bool(days[day]), key
    return None, None


def load_existing_factor_cache(cache_dir: Path, *, as_of_date: str,
                               selected_keys: list[str] | None = None,
                               required_day: str | None = None) -> tuple[pd.DataFrame | None, dict]:
    """Project only needed columns from the latest existing v45 Parquet; no mkdir."""
    try:
        as_of = datetime.strptime(as_of_date, "%Y%m%d").date()
    except ValueError:
        raise ValueError("as_of_date must be YYYYMMDD") from None
    keys = selected_keys or []
    if len(keys) > 6 or len(set(keys)) != len(keys) or any(key not in _FACTOR_INDEX for key in keys):
        raise ValueError("use at most six distinct known factor keys")
    folder = cache_dir / "factor_table"
    if _FACTOR_TABLE_VERSION != "v45":
        return None, {"available": False, "reason": "factor version requires review"}
    candidates = []
    paths = ([folder / f"{required_day}_{_FACTOR_TABLE_VERSION}.parquet"] if required_day
             else folder.glob(f"????????_{_FACTOR_TABLE_VERSION}.parquet"))
    for path in paths:
        if not path.is_file():
            continue
        if path.is_symlink():
            continue
        day = path.name.split("_", 1)[0]
        if len(day) == 8 and day.isdigit() and day <= as_of_date and (not required_day or day <= required_day):
            candidates.append(path)
    if not candidates:
        if required_day:
            return None, {"available": False, "reason": "closed session cache missing or pending",
                          "required_day": required_day}
        return None, {"available": False, "reason": "no existing versioned factor cache"}
    path = max(candidates, key=lambda item: item.name)
    factor_date = datetime.strptime(path.name[:8], "%Y%m%d").date()
    age_days = (as_of - factor_date).days
    if required_day and path.name[:8] != required_day:
        return None, {"available": False, "reason": "latest closed session cache missing",
                      "required_day": required_day, "factor_date": factor_date.isoformat()}
    stat = path.stat()
    modified = datetime.fromtimestamp(stat.st_mtime, ZoneInfo("Asia/Shanghai"))
    if required_day and (modified.date() < factor_date or
                         (modified.date() == factor_date and modified.hour < 15)):
        return None, {"available": False, "reason": "cache predates session close"}
    if not required_day and age_days > 7:
        return None, {"available": False, "reason": "factor cache is older than seven calendar days",
                      "factor_date": factor_date.isoformat(), "age_calendar_days": age_days}
    parquet = pq.ParquetFile(path)
    if not 0 < parquet.metadata.num_rows <= 10000 or stat.st_size > 32 * 1024**2:
        return None, {"available": False, "reason": "factor cache size outside limits"}
    schema = set(parquet.schema_arrow.names)
    required = set(_DISPLAY)
    required |= {_FACTOR_INDEX[key]["col"] for key in keys}
    missing = sorted(required - schema)
    if missing:
        return None, {"available": False, "reason": "factor cache lacks required columns",
                      "factor_date": factor_date.isoformat(), "missing_columns": missing}
    frame = parquet.read(columns=sorted(required), use_threads=False).to_pandas()
    if (frame.ts_code.isna().any() or not frame.ts_code.is_unique
            or path.stat().st_mtime_ns != stat.st_mtime_ns):
        return None, {"available": False, "reason": "unstable or duplicate factor cache"}

    if required_day:
        daily_path = cache_dir / "tushare_daily" / f"{required_day}.parquet"
        if not daily_path.is_file() or daily_path.is_symlink():
            return None, {"available": False, "reason": "daily cross-check missing"}
        daily_stat = daily_path.stat()
        daily = pq.ParquetFile(daily_path)
        if daily.metadata.num_rows != len(frame) or daily_stat.st_size > 32 * 1024**2:
            return None, {"available": False, "reason": "daily universe mismatch"}
        ref = daily.read(columns=["ts_code", "trade_date", "close"], use_threads=False).to_pandas()
        if (not {"ts_code", "trade_date", "close"}.issubset(ref)
                or set(ref.trade_date.astype(str)) != {required_day}
                or not ref.ts_code.is_unique or set(ref.ts_code) != set(frame.ts_code)
                or daily_path.stat().st_mtime_ns != daily_stat.st_mtime_ns):
            return None, {"available": False, "reason": "daily dates or codes do not match"}
        closes = frame.ts_code.map(ref.set_index("ts_code").close)
        if not ((frame.close > 0) & ((frame.close - closes).abs() < 0.0001)).fillna(False).all():
            return None, {"available": False, "reason": "factor and daily closes do not match"}
        if any(not frame[_FACTOR_INDEX[k]["col"]].notna().any() for k in keys):
            return None, {"available": False, "reason": "requested factor has no usable values"}

    fields = sorted(required)
    missing_counts = {name: int(frame[name].isna().sum()) for name in fields}
    return frame, {"available": True, "missing_by_column": missing_counts,
                   "daily_cross_checked": required_day is not None, "source": "existing local factor_table Parquet",
                   "factor_date": factor_date.isoformat(), "factor_version": _FACTOR_TABLE_VERSION,
                   "modified_at_shanghai": modified.isoformat(timespec="seconds"),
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
    frame = factor_rows.copy()
    for field in {"rps120", "rps50"} & set(frame.columns):
        numeric = pd.to_numeric(frame[field], errors="coerce")
        frame[field] = numeric.where(numeric.between(0, 100))
    if mode == "factor" and not frame["rps120"].notna().any():
        return {"available": False, "reason": "no valid RPS120 for ranking"}
    mask = pd.Series(True, index=frame.index)
    if industry:
        mask &= frame["industry"].astype(str).eq(industry)
    if members is not None:
        mask &= frame["ts_code"].astype(str).isin(members)
    in_scope = int(mask.sum())
    eligible = mask & frame["rps120"].notna()
    for key in keys:
        field = _FACTOR_INDEX[key]["col"]
        if _FACTOR_INDEX[key]["op"] == "true" and not frame[field].dropna().isin([True, False]).all():
            return {"available": False, "reason": "invalid boolean factor"}
        eligible &= frame[field].notna()
        mask &= frame[field].notna()
        mask &= _apply_condition(frame, _FACTOR_INDEX[key]).fillna(False)
    if mode == "factor":
        mask &= frame["rps120"].notna()  # the published ranking key must be available
    factor_matches = int(mask.sum())
    live = {}
    for row in live_rows:
        ts, price = _number(row.get("ts")), _number(row.get("price"))
        if ts is not None and price is not None and price > 0 and 0 <= now_epoch - ts <= 300:
            live[str(row.get("ts_code"))] = row
    selected = frame[mask]
    if mode == "factor":
        selected = selected.sort_values(["rps120", "ts_code"], ascending=[False, True], na_position="last").head(limit)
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
        candidates.append({"ts_code": code, "name": str(row["name"]) if pd.notna(row["name"]) else None,
                           "industry": str(row["industry"]) if pd.notna(row["industry"]) else None,
                           "rps120": rps, "ret5_pct": _number(row.get("ret5")),
                           "factor_close": _number(row.get("close")),
                           "ma20": ma20, "ma60": ma60,
                           "live_price": price, "live_pct_chg": _number(quote.get("pct_chg")) if quote else None,
                           "quote_time_utc": datetime.fromtimestamp(quote["ts"], timezone.utc).isoformat(timespec="seconds") if quote else None,
                           "distance_to_ma20_pct": distance})
    if mode == "pullback":
        candidates.sort(key=lambda row: (-row["rps120"], row["ts_code"]))
    return {"available": True, "mode": mode, "factor_date": factor_date,
            "factor_version": _FACTOR_TABLE_VERSION,
            "query_time_utc": datetime.fromtimestamp(now_epoch, timezone.utc).isoformat(timespec="seconds"),
            "filters": [dict(_FACTOR_INDEX[key]) for key in keys],
            "industry": industry or None, "members_filter": members is not None,
            "coverage": {"factor_rows": len(frame), "scope_rows": in_scope, "complete_rows": int(eligible.sum()),
                         "factor_matches": factor_matches,
                         "recent_snapshot_rows": len(live),
                         "candidate_count": factor_matches if mode == "factor" else len(candidates)},
            "record_count": min(limit, len(candidates)), "rows": candidates[:limit],
            "caliber": ("Closed-session v45 factors only. No live indicators. RPS120 descending. "
                        "Prices in CNY, returns in percent. Website unadjusted daily prices; check corporate actions."
                        if mode == "factor" else "factor columns are from the existing prior-close v45 table; "
                        "live price is from a Web snapshot no older than five minutes; "
                        "pullback uses website near-MA20 band [-1.5%, +3%], RPS120>=70 and MA20>=MA60"),
            "notice": "Research watchlist only; verify quote source, support, invalidation and risk before any decision."}
