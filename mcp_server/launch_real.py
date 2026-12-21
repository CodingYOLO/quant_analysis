"""Absolute-path entry point for the isolated real snapshot server."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_server.real_server import build_real_server  # noqa: E402
from mcp_server.ssh_tunnel import ManagedRealAccess  # noqa: E402


if __name__ == "__main__":
    access = ManagedRealAccess()
    try:
        build_real_server(access).run(transport="stdio")
    finally:
        access.close()
