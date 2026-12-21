"""Read a small local release policy on each authenticated request. No admin route."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from mcp_server.v1 import validate

SUPPORTED = frozenset({"archive", "research", "concept", "flow", "quotes", "etf", "screen_count"})
CLOSE_SECTORS = frozenset({"close_industry", "close_concept", "close_flow"})
DAILY = frozenset({"daily_bars", "daily_indicators"})
EXTENDED = SUPPORTED | CLOSE_SECTORS | DAILY | {"last_breadth", "screen_candidates", "screen_changes", "weakest"}
PATH = Path.home() / ".config" / "astock-agent" / "mcp-batch.json"


def checked(options):
    if not options <= EXTENDED:
        raise ValueError("Unreviewed batch scope")
    validate((options & SUPPORTED) - {"archive"})
    if "weakest" in options and not options & {"research", "concept", "close_industry", "close_concept"}:
        raise ValueError("Ranking order requires a sector")
    for child, parent in (("screen_candidates", "screen_count"), ("screen_changes", "screen_candidates"),
                          ("close_flow", "close_industry")):
        if child in options and parent not in options:
            raise ValueError("Missing research scope")
    return options


def read_scopes(maximum, path):
    """Untrusted, absent or inconsistent policy disables *all* additions."""
    try:
        directory = path.parent.lstat()
        if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid()
                or directory.st_mode & 0o077 or path.parent.resolve() != path.parent):
            return frozenset()
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or info.st_mode & 0o077 or not 0 < info.st_size <= 1024):
                return frozenset()
            raw = os.read(fd, 1025)
            if len(raw) != info.st_size or os.fstat(fd).st_mtime_ns != info.st_mtime_ns:
                return frozenset()
        finally:
            os.close(fd)
        entries = json.loads(raw)
        if not isinstance(entries, list) or any(type(k) is not str for k in entries):
            return frozenset()
        options = frozenset(entries)
        if len(entries) != len(options) or not options <= maximum:
            return frozenset()
        return options
    except (OSError, ValueError, RecursionError, RuntimeError):
        return frozenset()


def current(maximum, path=PATH):
    try:
        return checked(read_scopes(maximum, path))
    except ValueError:
        return frozenset()
