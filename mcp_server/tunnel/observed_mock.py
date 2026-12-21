"""The two existing synthetic tools, with anonymous per-run counters only."""
import os
import sys
from pathlib import Path

if "CONTROL_PLANE_API_KEY" in os.environ or "OPENAI_API_KEY" in os.environ:
    raise SystemExit("Refusing to inherit credentials")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mcp_server.data_access import MockDataAccess
from mcp_server.server import build_server


class CountedMock(MockDataAccess):
    @staticmethod
    def _count(result, code):
        if result.get("data_kind") != "MOCK":
            raise RuntimeError("Unexpected data kind")
        with open("calls", "ab") as stream:
            stream.write(code)
        return result

    def market_overview(self):
        return self._count(super().market_overview(), b"M")

    def stock_quote(self, code):
        return self._count(super().stock_quote(code), b"Q")


if __name__ == "__main__":
    # The launcher supplies an empty, private working directory for each run.
    build_server(CountedMock()).run(transport="stdio")
