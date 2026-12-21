"""Absolute-path entry point so desktop and CLI work from any current directory."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_server.server import build_server  # noqa: E402


if __name__ == "__main__":
    build_server().run(transport="stdio")
