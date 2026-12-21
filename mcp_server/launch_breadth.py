"""Disabled ChatGPT candidate. Never point the MOCK plugin at this file."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp_server.v1 import ENABLED


def main():
    if ENABLED != {"market"}:
        raise SystemExit("Breadth only: disabled until a separately approved market release.")
    from mcp_server.breadth_only import build_breadth_server
    from mcp_server.ssh_tunnel import ManagedRealAccess

    access = ManagedRealAccess()
    try:
        build_breadth_server(access).run(transport="stdio")
    finally:
        access.close()


if __name__ == "__main__":
    main()
