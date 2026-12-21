"""Fixed local capability catalog. No financial-data or production access."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from mcp_server.v1 import ENABLED, TOOLS, validate


@lru_cache(maxsize=1)
def _load_catalog() -> dict:
    path = Path(__file__).with_name("capabilities.json")
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def get_data_capabilities(features=ENABLED) -> dict:
    """Return a copy so callers cannot mutate process-wide catalog state."""
    catalog = json.loads(json.dumps(_load_catalog(), ensure_ascii=False))
    scopes = validate(features)
    unavailable = []
    for item in catalog["not_enabled"]:
        key = item.get("scope")
        if key in scopes:
            catalog["enabled_tools"].append({"name": TOOLS[key], "data": item["capability"],
                                             "source": item["source"], "limits": item["limits"]})
        else:
            unavailable.append(item)
    catalog["not_enabled"] = unavailable
    catalog["v1_scopes"] = sorted(scopes)
    return catalog
