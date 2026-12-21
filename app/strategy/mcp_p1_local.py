"""P1 K-line/indicator preview: local or injected bars only, no provider or network.

The opt-in website daily study reuses build_local_kline. Callers must label synthetic
inputs MOCK and must verify upstream AI-transfer permission before real exposure.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Callable

import pandas as pd

from app.data.kline_loader import apply_qfq
from app.factors import core as factors
from app.strategy.stock_profile import _resample_ohlc


CODE = re.compile(r"\d{6}\.(?:SH|SZ|BJ)\Z")
DATE = re.compile(r"\d{8}\Z")
FREQUENCIES = {"D": None, "W": "W-FRI", "M": "ME"}
OHLC = ("open", "high", "low", "close")
MAX_SYMBOLS = 5
MAX_OUTPUT_BARS = 120


def exact_cache_bars(cache_root: Path, symbol: str, start: str, end: str,
                     *, adjustment: str) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    """Read only existing Tushare stock cache files; no mkdir, provider, or fallback."""
    _validate_symbol_date(symbol, start, end)
    from app.strategy.realtime_hub import _is_a_stock
    if not _is_a_stock(symbol):
        raise ValueError("stock daily cache is not an ETF or index source")
    if adjustment not in ("none", "qfq"):
        raise ValueError("adjustment must be none or qfq")
    key = f"{symbol}_{start}_{end}.parquet"
    daily_path = cache_root / "tushare_stock_daily" / key
    if not daily_path.is_file():
        return None, None
    daily = pd.read_parquet(daily_path)
    daily.attrs["data_kind"] = "REAL_LOCAL_CACHE"
    if adjustment == "none":
        return daily, None
    adj_path = cache_root / "tushare_stock_adj" / key
    return daily, pd.read_parquet(adj_path) if adj_path.is_file() else None


def covering_cache_bars(cache_root: Path, symbol: str, start: str, end: str,
                        *, adjustment: str) -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    """Reuse a single covering cached interval without writing or fetching data."""
    _validate_symbol_date(symbol, start, end)
    from app.strategy.realtime_hub import _is_a_stock
    if not _is_a_stock(symbol) or adjustment not in ("none", "qfq"):
        raise ValueError("only stock cache with none/qfq adjustment is supported")

    def choose(folder: str) -> Path | None:
        directory = cache_root / folder
        if not directory.is_dir():
            return None
        pattern = re.compile(re.escape(symbol) + r"_(\d{8})_(\d{8})\.parquet\Z")
        candidates = []
        for file in directory.iterdir():
            match = pattern.fullmatch(file.name)
            if match and file.is_file() and match[1] <= start and match[2] >= end:
                candidates.append((int(match[2]) - int(match[1]), file.name, file))
        return min(candidates)[2] if candidates else None

    daily_path = choose("tushare_stock_daily")
    if daily_path is None:
        return None, None
    daily = pd.read_parquet(daily_path)
    daily = daily[daily["trade_date"].astype(str).between(start, end)].copy()
    daily.attrs["data_kind"] = "REAL_LOCAL_CACHE"
    if adjustment == "none":
        return daily, None
    adj_path = choose("tushare_stock_adj")
    if adj_path is None:
        return daily, None  # build_local_kline will reject missing qfq factors
    adj = pd.read_parquet(adj_path)
    return daily, adj[adj["trade_date"].astype(str).between(start, end)].copy()


def _validate_symbol_date(symbol: str, start: str, end: str) -> None:
    if not CODE.fullmatch(symbol) or not DATE.fullmatch(start) or not DATE.fullmatch(end) or start > end:
        raise ValueError("use canonical symbol and ordered YYYYMMDD dates")


def _validated_daily(daily: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(daily, pd.DataFrame) or daily.empty:
        raise ValueError("daily bars unavailable")
    required = {"trade_date", *OHLC, "vol"}
    if not required <= set(daily.columns):
        raise ValueError("daily bars missing required columns")
    frame = daily.copy()
    frame["trade_date"] = frame["trade_date"].astype(str)
    if frame["trade_date"].duplicated().any() or not frame["trade_date"].map(lambda x: bool(DATE.fullmatch(x))).all():
        raise ValueError("daily dates must be unique YYYYMMDD values")
    frame = frame.sort_values("trade_date").reset_index(drop=True)
    for col in (*OHLC, "vol"):
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
        if frame[col].isna().any() or not frame[col].map(math.isfinite).all():
            raise ValueError("daily bars contain missing or nonfinite OHLCV")
    if ((frame["low"] > frame[["open", "close", "high"]].min(axis=1)) |
            (frame["high"] < frame[["open", "close", "low"]].max(axis=1)) |
            (frame[list(OHLC)] <= 0).any(axis=1) | (frame["vol"] < 0)).any():
        raise ValueError("daily OHLCV bounds are inconsistent")
    return frame


def _qfq_or_error(daily: pd.DataFrame, adj: pd.DataFrame | None) -> pd.DataFrame:
    if not isinstance(adj, pd.DataFrame) or adj.empty or not {"trade_date", "adj_factor"} <= set(adj.columns):
        raise ValueError("complete adjustment factors required for qfq")
    if adj["trade_date"].astype(str).duplicated().any():
        raise ValueError("duplicate adjustment dates")
    clean_adj = adj.copy()
    clean_adj["trade_date"] = clean_adj["trade_date"].astype(str)
    factors_by_day = clean_adj.set_index("trade_date")["adj_factor"]
    matched = pd.to_numeric(daily["trade_date"].map(factors_by_day), errors="coerce")
    if matched.isna().any() or not matched.map(math.isfinite).all() or (matched <= 0).any():
        raise ValueError("qfq factor coverage incomplete; no raw-price fallback")
    return apply_qfq(daily, adj)


def _last_number(series: pd.Series) -> float | None:
    value = series.iloc[-1]
    return round(float(value), 4) if pd.notna(value) and math.isfinite(float(value)) else None


def indicator_snapshot(bars: pd.DataFrame) -> dict:
    """Reuse existing project MA/MACD/KDJ formulas; add standard BOLL 20/2."""
    close = bars["close"].astype(float).reset_index(drop=True)
    high = bars["high"].astype(float).reset_index(drop=True)
    low = bars["low"].astype(float).reset_index(drop=True)
    ma_values = {f"ma{window}": _last_number(factors.ma(close, window)) for window in (5, 10, 20, 60)}
    macd = factors.macd(close)
    kdj = factors.kdj(close, high, low)
    mid = factors.ma(close, 20)
    sigma = close.rolling(20, min_periods=20).std(ddof=0)
    return {"ma": ma_values,
            "macd_12_26_9": {key: _last_number(macd[key]) for key in ("dif", "dea", "hist")},
            "boll_20_2": {"mid": _last_number(mid), "upper": _last_number(mid + 2 * sigma),
                          "lower": _last_number(mid - 2 * sigma)},
            "kdj_9_3_3": ({key: _last_number(kdj[key]) for key in ("k", "d", "j")}
                           if len(close) >= 9 else {"k": None, "d": None, "j": None}),
            "warmup_bars": {"ma60": 60, "macd": 34, "boll": 20, "kdj": 9}}


def _closed_periods(frame, rule, day, next_session):
    if not rule:
        return frame, True
    bars = _resample_ohlc(frame, rule)
    end = str(bars.iloc[-1].trade_date)
    complete = end == day or bool(next_session and end < next_session)
    # A covering cache may start mid-week or mid-month.
    return (bars if complete else bars.iloc[:-1]).iloc[1:], complete


def build_local_kline(symbol: str, asset_type: str, daily: pd.DataFrame | None,
                      adj: pd.DataFrame | None, *, frequency: str, adjustment: str,
                      closed_through: str | None = None, output_bars: int = MAX_OUTPUT_BARS,
                      next_session: str | None = None) -> dict:
    """Build bounded D/W/M bars and latest indicators from supplied rows only."""
    if not CODE.fullmatch(symbol) or asset_type not in ("stock", "ETF"):
        raise ValueError("invalid symbol or asset type")
    if frequency not in FREQUENCIES or adjustment not in ("none", "qfq") or not 1 <= output_bars <= MAX_OUTPUT_BARS:
        raise ValueError("invalid frequency, adjustment or output limit")
    if asset_type == "ETF" and adjustment != "none":
        raise ValueError("ETF adjustment requires a verified fund-specific factor source")
    for day in (closed_through, next_session):
        if day is not None:
            if not DATE.fullmatch(day):
                raise ValueError("calendar dates must be YYYYMMDD")
            pd.to_datetime(day, format="%Y%m%d")
    if next_session and (not closed_through or next_session <= closed_through):
        raise ValueError("invalid confirmed session range")
    if daily is None:
        return {"data_kind": "UNKNOWN", "symbol": symbol, "asset_type": asset_type,
                "available": False, "reason": "no authorized cache or injected bars"}
    data_kind = daily.attrs.get("data_kind", "MOCK")
    if data_kind not in ("MOCK", "REAL_LOCAL_CACHE"):
        raise ValueError("untrusted input provenance")
    frame = _validated_daily(daily)
    unavailable = dict(data_kind=data_kind, symbol=symbol, asset_type=asset_type,
                       available=False, closed_through=closed_through)
    if closed_through:
        # Cut off BEFORE anchoring qfq, resampling or computing any indicator.
        frame = frame[frame.trade_date <= closed_through].copy()
        if frame.empty or frame.iloc[-1].trade_date != closed_through:
            return {**unavailable, "reason": "target close missing"}
    latest_date = str(frame.iloc[-1].trade_date)
    if adjustment == "qfq":
        frame = _qfq_or_error(frame, adj)
    rule = FREQUENCIES[frequency]
    complete = False
    if closed_through:
        frame, complete = _closed_periods(frame, rule, closed_through, next_session)
        if frame.empty:
            return {**unavailable, "reason": "no confirmed full period"}
    elif rule:
        frame = _resample_ohlc(frame, rule)
    selected = frame.tail(output_bars)
    items = [{"period_end": str(row["trade_date"]),
              **{col: round(float(row[col]), 4) for col in OHLC},
              "vol": round(float(row["vol"]), 4)} for _, row in selected.iterrows()]
    return {"data_kind": data_kind, "symbol": symbol, "asset_type": asset_type,
            "available": True, "frequency": frequency, "adjustment": adjustment,
            "bars": items, "record_count": len(items), "source_daily_last_date": latest_date,
            "closed_through": closed_through,
            "last_bar_closed": bool(closed_through),
            "excluded_last_partial": bool(closed_through and not complete),
            "period_close_note": "weekly/monthly last period is unconfirmed without an exchange calendar"
                                 if rule and not closed_through else None,
            "indicators": indicator_snapshot(frame),
            "caliber": "reuse app.factors.core MA/MACD/KDJ and stock_profile D/W/M resampling; BOLL uses 20 bars, population std, 2 sigma"}


def batch_local_indicators(symbols: list[str], load: Callable[[str], tuple[str, pd.DataFrame | None, pd.DataFrame | None]],
                           *, frequency: str, adjustment: str, closed_through: str | None = None,
                           next_session: str | None = None) -> dict:
    """Up to five injected symbols, no fallback fetch; preserve individual gaps."""
    if not 1 <= len(symbols) <= MAX_SYMBOLS or len(set(symbols)) != len(symbols) or any(
            not CODE.fullmatch(symbol) for symbol in symbols):
        raise ValueError("use 1..5 distinct canonical symbols")
    rows = []
    for symbol in symbols:
        asset_type, daily, adj = load(symbol)
        rows.append(build_local_kline(symbol, asset_type, daily, adj, frequency=frequency,
                                      adjustment=adjustment, closed_through=closed_through,
                                      output_bars=1, next_session=next_session))
    kinds = {row["data_kind"] for row in rows}
    return {"data_kind": kinds.pop() if len(kinds) == 1 else "MIXED_LOCAL", "rows": rows,
            "record_count": len(rows), "note": "local preview; cache data is not approved for model transfer"}


def _structure(frame: pd.DataFrame) -> dict:
    """Only use past bars for boundaries and volume baseline."""
    last = frame.iloc[-1]
    prior = frame.iloc[:-1].tail(20)
    close = float(last["close"])
    avg = factors.ma(frame["close"].astype(float), 20)
    ma20 = _last_number(avg)
    previous = _last_number(avg.iloc[:-1]) if len(avg) > 1 else None
    trend = "unknown"
    if ma20 and previous:
        trend = ("up" if close > ma20 > previous else
                 "down" if close < ma20 < previous else "mixed")
    support = float(prior.low.min()) if len(prior) == 20 else None
    resistance = float(prior.high.max()) if len(prior) == 20 else None
    volume = float(prior.vol.mean()) if len(prior) == 20 else None
    return {"direction": trend, "as_of": str(last.trade_date),
            "distance_ma20_pct": round((close / ma20 - 1)*100, 3) if ma20 else None,
            "prior20_low": support, "prior20_high": resistance,
            "position": ("unknown" if support is None else "below_prior_low" if close < support
                         else "above_prior_high" if close > resistance else "inside"),
            "volume_vs_prior20": round(float(last.vol) / volume, 3) if volume else None}


def compare_closed_trends(symbol, asset_type, daily, adj, *, adjustment, closed_through,
                          next_session=None):
    """Offline D/W/M comparison. Dates come from an already verified calendar.

    Anchor adjustment to the closed cut-off. The next session can certify that
    the last W/M bucket is complete, even if the normal period end is a holiday.
    """
    if not CODE.fullmatch(symbol) or asset_type not in {"stock", "ETF"}:
        raise ValueError("invalid symbol or asset type")
    if adjustment not in {"none", "qfq"} or (asset_type == "ETF" and adjustment != "none"):
        raise ValueError("unverified adjustment")
    for day in (closed_through, next_session):
        if day is not None:
            if not DATE.fullmatch(day):
                raise ValueError("invalid calendar date")
            pd.to_datetime(day, format="%Y%m%d")
    if not closed_through or (next_session and next_session <= closed_through):
        raise ValueError("invalid confirmed session range")
    kind = daily.attrs.get("data_kind", "MOCK") if daily is not None else "UNKNOWN"
    base = {"symbol": symbol, "asset_type": asset_type, "data_kind": kind, "adjustment": adjustment,
            "closed_through": closed_through, "minutes": "unavailable"}
    if daily is None:
        return {**base, "available": False, "reason": "no bars"}
    if kind not in {"MOCK", "REAL_LOCAL_CACHE"}:
        raise ValueError("untrusted input provenance")
    frame = _validated_daily(daily)
    frame = frame[frame.trade_date <= closed_through].copy()
    if frame.empty or frame.iloc[-1].trade_date != closed_through:
        return {**base, "available": False, "reason": "target close missing"}
    if adjustment == "qfq":
        frame = _qfq_or_error(frame, adj)
    periods = {}
    for freq, rule in FREQUENCIES.items():
        bars, complete = _closed_periods(frame, rule, closed_through, next_session)
        entry = {"closed_bars": len(bars), "excluded_last_partial": not complete}
        if not bars.empty:
            entry.update(_structure(bars))
        else:
            entry["direction"] = "unknown"
        periods[freq] = entry
    signs = {item["direction"] for item in periods.values()}
    verdict = ("conflict" if {"up", "down"} <= signs else "insufficient" if "unknown" in signs
               else "aligned" if signs in ({"up"}, {"down"}) else "mixed")
    return {**base, "available": True, "periods": periods, "comparison": verdict,
            "note": "D/W/M only. Close vs rising/falling MA20. Prior 20 bars exclude current. "
                    "W/M labels are period ends. Missing trading sessions within the input are not certified."}
