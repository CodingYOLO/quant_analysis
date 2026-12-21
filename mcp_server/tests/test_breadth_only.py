"""Dedicated one-tool channel. All fixtures and all transport are offline."""
import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
import sys

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.mcpserver.exceptions import ToolError

from mcp_server.breadth_only import build_breadth_server, project
from mcp_server.p0_preview import SHANGHAI, source_status

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 21, 10, tzinfo=SHANGHAI)


def sample():
    t = NOW.timestamp()
    return dict(data_kind="MOCK", source="MOCK memory", trade_date="2026-12-21",
                live=True, available=True, provisional=True, timeliness="live", sample_at_epoch=t,
                warnings=["DO_NOT_COPY"],
                status=dict(data_kind="MOCK", **{k:v for k,v in source_status(
                    now=NOW, trade_day=True, running=True, source="全推",
                    fullpush_updated_at=t, snapshot_updated_at=t).items()
                    if not k.startswith("snapshot") and not k.startswith("fullpush_age")
                    and "within" not in k}),
                coverage=dict(snapshot_a_shares=6, included=3, coverage_ratio=.5, oldest_epoch=t-20,
                              latest_epoch=t-2, max_age_seconds=300, volume_unknown=1,
                              excluded_merged=1, excluded_invalid_or_stale=1,
                              excluded_halted_or_no_trade=1, denominator="DO_NOT_COPY"),
                overview=dict(stock_count=3, breadth=dict(up=1, flat=1, down=1, up_ratio=.333333)))


def test_disabled_without_specific_scope():
    for scopes in [set(), {"quotes"}, {"market","quotes"}, {"market","research"}]:
        with pytest.raises(ValueError):
            build_breadth_server(None, features=scopes)
    result = subprocess.run([sys.executable,"-I","-B",str(ROOT/"mcp_server/launch_breadth.py")],
                            input=b"", capture_output=True, timeout=5)
    assert result.returncode != 0 and b"disabled" in result.stderr


def test_strict_reprojection_and_checks():
    body = sample()
    data = project(body, now=NOW, mock=True)
    assert data["live"] and data["partial"] and data["volume_unknown"]==1
    assert data["coverage_ratio"]==.5 and data["up_ratio"]==.333333
    assert "DO_NOT_COPY" not in str(data)
    with pytest.raises(ValueError):
        project(body, now=NOW)
    with pytest.raises(RuntimeError):
        project(dict(body, holdings=["NEVER_EXPORT"]), now=NOW, mock=True)
    body["coverage"]["excluded_merged"]=0
    with pytest.raises(ValueError):
        project(body, now=NOW, mock=True)


@pytest.mark.parametrize("field,change", [
    ("status", {"source":"other"}), ("status", {"trade_day_confirmed":None}),
    ("status", {"feed_running":False}), ("status", {"freshness":"stale_or_missing"}),
    ("status", {"fullpush_updated_at_utc":(NOW-timedelta(seconds=16)).isoformat()}),
    ("coverage", {"oldest_epoch": NOW.timestamp()-301}),
    ("coverage", {"latest_epoch": NOW.timestamp()+1}),
    ("coverage", {"latest_epoch": NOW.timestamp()-16}),
])
def test_fail_without_disclosing_counts(field,change):
    data=sample()
    data[field].update(change)
    answer=project(data, now=NOW, mock=True)
    assert not answer["available"] and not answer["live"] and "up" not in answer


@pytest.mark.parametrize("when", [NOW.replace(hour=12), NOW.replace(hour=16),
                                  NOW+timedelta(days=1),NOW+timedelta(seconds=14)])
def test_expiration_and_session_switches(when):
    result=project(sample(),now=when,mock=True)
    assert not result["live"] and "included" not in result


def test_only_one_tool_over_stdio_with_website_mock():
    async def run():
        p = StdioServerParameters(command=sys.executable, cwd=str(ROOT),
            args=["-B", "-m", "mcp_server.tests.test_market_pipeline", "breadth"])
        async with stdio_client(p) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert [tool.name for tool in tools]==["get_market_overview"]
            assert tools[0].input_schema["additionalProperties"] is False
            assert tools[0].annotations.read_only_hint
            assert (await session.call_tool("get_real_stock_snapshot",{})).is_error
            assert (await session.call_tool("get_market_overview",{"codes":"invalid"})).is_error
            response=await session.call_tool("get_market_overview",{})
            assert not response.is_error, response.content
            body=response.structured_content
            assert body["data_kind"]=="MOCK" and body["live"]
            assert (body["up"],body["down"],body["flat"],body["included"])==(2,0,1,3)
            assert body["up_ratio"]==.666667 and body["coverage_ratio"]==1
            assert "NEVER_EXPORT" not in str(response) and "600001.SH" not in str(response)
    asyncio.run(run())


def test_provider_failure_is_redacted_and_repeated_read_throttled():
    from unittest.mock import Mock

    async def run():
        fake = Mock()
        fake.market.side_effect = RuntimeError("NEVER_SHARE_THIS")
        server = build_breadth_server(fake, features={"market"}, mock=True, clock=lambda: NOW)
        with pytest.raises(ToolError, match="Breadth unavailable") as caught:
            await server.call_tool("get_market_overview", {})
        assert "NEVER_SHARE_THIS" not in str(caught.value)
        with pytest.raises(ToolError) as throttle:
            await server.call_tool("get_market_overview", {})
        assert "Pause before" in str(throttle.value)
        fake.market.assert_called_once_with()

    asyncio.run(run())


def test_same_sample_comparison_only():
    from mcp_server.verify_breadth import compare_sample

    web = sample()
    result = project(web, now=NOW, mock=True)
    assert compare_sample(web, result) == "match"
    assert compare_sample(web, dict(result, up=0)) == "mismatch"
    assert compare_sample(web, dict(result, up=True)) == "mismatch"
    assert compare_sample(web, dict(result, included=9)) == "mismatch"
    assert compare_sample(web, dict(result, sample_at_epoch=0)) == "different_sample"
    assert compare_sample(web, dict(result, data_kind="REAL")) == "unavailable"
    assert compare_sample(web, dict(result, live=False)) == "unavailable"
