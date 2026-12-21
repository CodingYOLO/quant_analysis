"""Boundary tests for the operational response. No quotes, archives, SSH or Keychain."""
import asyncio
from datetime import datetime, timedelta

import pytest

from mcp_server.tunnel import archive_check as check, breadth_control as runner
from mcp_server.tunnel.control import Failure

NOW = datetime(2026,12,21,18,30,tzinfo=check.SHANGHAI)
TIMES = [NOW.date().isoformat(),"15:00:06","15:00:08",NOW.isoformat()]


@pytest.mark.parametrize("payload", [TIMES + ["private"], {"up":1}, TIMES[:2],
    ["2001-01-01", *TIMES[1:]], [TIMES[0],"15:00:09",*TIMES[2:]],
    [TIMES[0],"15:00:06","15:06:00", TIMES[-1]], [*TIMES[:3], NOW.replace(tzinfo=None).isoformat()]])
def test_reject_unexpected_fields_and_dates(payload):
    with pytest.raises(ValueError):
        check.report(payload, NOW)


def test_expiry_and_overnight():
    for delta in (-1,901,86400):
        with pytest.raises(ValueError):
            check.report(TIMES, NOW+timedelta(seconds=delta))
    ok=check.report(TIMES, NOW)
    assert not ok["available"] and ok["archive_verified"] and not ok["live"]
    assert not set(ok).intersection({"up", "down", "flat", "total", "included","up_ratio","coverage_ratio"})
    assert ok["data_kind"] == "SITE_ARCHIVE_CHECK"


def test_latest_check_has_fresh_verification_without_relaxing_legacy():
    compile(check.check_script(latest=True), "<latest>", "exec")
    now = NOW.replace(day=22, hour=1)
    receipt = [*TIMES[:3], now.isoformat()]
    result = check.report(receipt, now, latest=True)
    assert result["historical"] and not result["live"] and not result["available"]
    assert result["trade_date"] == TIMES[0] and result["verified_at"] == now.isoformat()
    with pytest.raises(ValueError):
        check.report(receipt, now)
    for invalid in (TIMES, receipt + ["bad"], ["2026-12-20", *receipt[1:]],
                    ["2026-12-23", *receipt[1:]], ["2026-10-20", *receipt[1:]]):
        with pytest.raises(ValueError):
            check.report(invalid, now, latest=True)


def test_financial_scope_must_be_off(monkeypatch):
    with pytest.raises(Failure):
        runner.check_only({"enabled":False,"archive_enabled":True}, "")
    monkeypatch.setattr(runner, "ENABLED", {"market"})
    with pytest.raises(Failure):
        runner.check_only({"enabled":False,"archive_enabled":False}, "")


@pytest.mark.parametrize("granted",[True,False])
def test_only_operational_output_after_approval(granted,monkeypatch):
    from mcp.server.mcpserver.exceptions import ToolError

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW
    monkeypatch.setattr(check,"datetime", Clock)
    log=[]
    server=check.build(TIMES, lambda:log.append("approve") or granted,lambda: log.append("done"))

    async def run():
        tools=await server.list_tools()
        assert [t.name for t in tools]==["get_market_overview"]
        assert not tools[0].input_schema["additionalProperties"]
        with pytest.raises(ToolError):
            await server.call_tool("get_market_overview", {"code":"invalid"})
        assert log==[]
        if granted:
            await server.call_tool("get_market_overview", {})
            assert log==["approve","done"]
        else:
            with pytest.raises(ToolError):
                await server.call_tool("get_market_overview", {})
            assert log==["approve"]
        with pytest.raises(ToolError):
            await server.call_tool("get_market_overview", {})
        assert log.count("approve")==1
    asyncio.run(run())
