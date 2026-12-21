"""A narrow, separately gated close replay. Never send the board or Parquet rows."""
from __future__ import annotations

import json
import math
import re
from datetime import datetime
from pathlib import Path

from mcp_server.p0_preview import SHANGHAI

TAG = "web_close_replay_v1"
FIELDS = {"schema", "data_kind", "session", "trade_date", "as_of", "saved_at",
          "live", "total", "up", "down", "flat"}


def _require(test):
    if not test:
        raise ValueError("Unverified closing archive")


def _local(now):
    _require(now.utcoffset() is not None)
    stamp = now.astimezone(SHANGHAI)
    _require(stamp.weekday() < 5 and (stamp.hour, stamp.minute) >= (15, 2))
    return stamp


def _time(day, raw):
    _require(isinstance(raw, str) and re.fullmatch(r"15:[0-5]\d:[0-5]\d", raw))
    return datetime.fromisoformat(day + "T" + raw).replace(tzinfo=SHANGHAI)


def project_close(data, *, now, mock=False):
    """Check the minimal server response again, without trusting labels from storage."""
    cur = _local(now)
    day = cur.date().isoformat()
    _require(type(data) is dict and data.keys() == FIELDS and data["schema"] == TAG
             and data["data_kind"] == ("MOCK" if mock else "REAL")
             and data["live"] is False and data["session"] == "after_close"
             and data["trade_date"] == day)
    origin, saved = [_time(day, data[k]) for k in ("as_of", "saved_at")]
    _require(origin <= saved <= cur and (saved - origin).total_seconds() <= 300)
    total, up, down, flat = [data[k] for k in ("total", "up", "down", "flat")]
    _require(all(type(x) is int and x >= 0 for x in (total, up, down, flat))
             and up + down + flat == total and 1000 <= total <= 20000)
    return dict(data_kind=data["data_kind"], source="MOCK archive" if mock else "Web closing board archive",
                trade_date=day, market_state="after_close", available=True, live=False,
                as_of=origin.isoformat(), archived_board_at=saved.isoformat(),
                checked_at=cur.isoformat(timespec="seconds"), unit="stocks", included=total,
                up=up, down=down, flat=flat, up_ratio=round(up / total, 6),
                coverage_ratio=None, official_close=False, per_symbol_source_verified=False,
                notice="已收盘。网站归档样本，非实时，非交易所正式收盘统计。"
                       "缺少逐股来源、时刻与停牌证据，无法核实全市场覆盖率。")


def _fingerprint(path, limit):
    info = path.stat()
    _require(path.is_file() and not path.is_symlink() and 0 < info.st_size <= limit)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def read_close(cache: Path, *, now, mock=False):
    """Website-side only. Read exactly today's two partitions after calendar confirmation."""
    import pyarrow.parquet as pq
    from mcp_server.factor_screen_preview import cached_session

    stamp = _local(now)
    day = stamp.strftime("%Y%m%d")
    _require(cached_session(cache, stamp) == (True, day))
    folder = cache / "tail_archive"
    _require(not folder.is_symlink())
    board = folder / f"board_{day}.json"
    tail = folder / f"tail_{day}.parquet"

    def versions():
        return _fingerprint(board, 2**20), _fingerprint(tail, 8 * 2**20)

    start = versions()
    for _, _, _, ns in start:
        written = datetime.fromtimestamp(ns / 1e9, SHANGHAI)
        _require(written.date() == stamp.date() and (written.hour, written.minute) >= (15, 2)
                 and written <= stamp)
    doc = json.loads(board.read_bytes())
    b = doc["board"]
    stats = b["breadth"]
    _require(doc["date"] == day and b["ok"] is True and type(b["count"]) is int
             and b["count"] == stats["total"])
    result = dict(schema=TAG, data_kind="MOCK" if mock else "REAL", session="after_close",
                  trade_date=stamp.date().isoformat(), as_of=b["as_of"], saved_at=doc["saved_at"],
                  live=False, **{k: stats[k] for k in ("up", "down", "flat", "total")})
    project_close(result, now=stamp, mock=mock)
    with pq.ParquetFile(tail) as pf:
        _require(pf.metadata.num_rows == stats["total"])
        cols = ["trade_date", "ts_code", "pct_chg", "close", "prev_close"]
        data = pf.read(columns=cols, use_threads=False).to_pydict()
    _require(set(data["trade_date"]) == {day} and len(set(data["ts_code"])) == stats["total"])
    _require(all(isinstance(code, str) and re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code)
                 for code in data["ts_code"]))
    for field in ("pct_chg", "close", "prev_close"):
        _require(all(type(v) in (int, float) and math.isfinite(v)
                     and (v > -100 if field == "pct_chg" else v > 0) for v in data[field]))
    pct = data["pct_chg"]
    _require(sum(v > 0 for v in pct) == stats["up"] and sum(v < 0 for v in pct) == stats["down"]
             and sum(v == 0 for v in pct) == stats["flat"] and versions() == start)
    return result
