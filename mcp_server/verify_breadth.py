"""Local acceptance check for two in-memory results. No network or persistence."""
from __future__ import annotations

from mcp_server.v1 import check_breadth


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
