"""Local acceptance check for two in-memory results. No network or persistence."""
from __future__ import annotations

from mcp_server.v1 import check_breadth


def compare_close(web, tool, *, now, mock=False):
    """Compare one server aggregate to a tool projection without re-reading either."""
    from mcp_server.close_breadth import project_close
    try:
        expected = project_close(web, now=now, mock=mock)
    except (ValueError, TypeError, KeyError):
        return "unavailable"
    if not isinstance(tool, dict) or tool.get("available") is not True:
        return "unavailable"
    if any(tool.get(k) != expected[k] for k in ("trade_date", "as_of", "archived_board_at")):
        return "different_sample"
    if (tool.keys() != expected.keys() or any(
            type(tool[k]) is not type(v) or tool[k] != v
            for k, v in expected.items() if k != "checked_at")):
        return "mismatch"
    # Query time may differ. Validate it separately from the source time.
    from datetime import datetime
    try:
        queried = datetime.fromisoformat(tool["checked_at"])
        saved = datetime.fromisoformat(expected["archived_board_at"])
        if not saved <= queried <= now:
            return "mismatch"
    except (TypeError, ValueError):
        return "mismatch"
    return "match"


def compare_sample(web, tool):
    """Use a separately captured Web sample, never retrieve another or log payloads."""
    check_breadth(web)
    if (not isinstance(tool, dict) or tool.get("data_kind") != web["data_kind"]
            or web.get("data_kind") != web["status"].get("data_kind")
            or any(item.get("available") is not True or item.get("live") is not True
                   for item in (tool, web))):
        return "unavailable"
    coverage = web["coverage"]
    if (not web.get("trade_date") or not web.get("sample_at_epoch")
            or web["trade_date"] != tool.get("trade_date")
            or web["sample_at_epoch"] != tool.get("sample_at_epoch")):
        return "different_sample"
    expected = {**web["overview"]["breadth"],
                "snapshot_a_shares": coverage["snapshot_a_shares"],
                "included": coverage["included"],
                "coverage_ratio": coverage["coverage_ratio"],
                "newest_epoch": coverage["latest_epoch"],
                "oldest_epoch": coverage["oldest_epoch"],
                "volume_unknown": coverage["volume_unknown"],
                "source": web["source"], "market_state": web["status"]["market_state"]}
    if any(tool.get(k) != v or type(tool.get(k)) is not type(v) for k, v in expected.items()):
        return "mismatch"
    return "match"
