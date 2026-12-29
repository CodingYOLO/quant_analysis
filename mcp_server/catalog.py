"""Fixed local capability catalog. No financial-data or production access."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from mcp_server.v1 import ENABLED, RULES, TOOLS, tool_enabled, validate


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
        if tool_enabled(key, scopes):
            catalog["enabled_tools"].append({"name": TOOLS[key], "data": item["capability"],
                                             "source": item["source"], "limits": item["limits"]})
        else:
            unavailable.append(item)
    catalog["not_enabled"] = unavailable
    catalog["rule_reference"] = {"labels": dict(RULES), "combination": "AND",
                                 "note": "Definitions only. No user strategies or match results."}
    catalog["v1_scopes"] = sorted(scopes)
    return catalog


def codex_capabilities(scopes) -> dict:
    """Describe active Codex grants, without inheriting the ChatGPT registry."""
    from mcp_server.batch_policy import DAILY

    catalog = get_data_capabilities()
    conditions = {
        "market": ({"market","archive","last_breadth"}, "get_market_overview",
                   "Live, same-day close and previous completed close are independent."),
        "research": ({"research","concept","close_industry","close_concept"}, "get_sector_rankings",
                     "Five groups per ranking. Weakest groups and estimated flows need additional grants."),
        "screen": ({"screen_count"}, "screen_cached_stocks",
                   "Count only by default. Candidates and intraday observations require separate grants."),
        "quotes": ({"quotes"}, "get_batch_quotes", "Up to eight symbols, ETFs require etf."),
        "technical": (DAILY, "get_stock_technical",
                      "Single stock, closed unadjusted daily sessions. Indicators and OHLC are independent."),
    }
    pending = []
    for item in catalog["not_enabled"]:
        condition = conditions.get(item.get("scope"))
        if not condition or not (scopes & condition[0]):
            pending.append(item)
            continue
        _, name, limits = condition
        catalog["enabled_tools"].append(dict(name=name, data=item["capability"], source=item["source"],
                                             limits=limits, approval="Mac read-only owner session"))
    from mcp_server import v2_tools, context_contract, v3_scenes, v3_pool_contract
    for name, kind in v2_tools.TOOLS.items():
        if v2_tools.visible(name,scopes):
            limits = {"study": v2_tools.parts(scopes), "context": context_contract.visible(scopes)}
            source = "Web closed cache"
            if kind == "scan" and "quotes" in scopes:
                limits["scan"] = "Closed factors. Optional with_quotes during continuous trading, up to five eligible matches."
                source += " and optional Web L1 batch"
            entry = dict(name=name,data=kind,source=source,
                         limits=limits.get(kind, "closed sessions only"))
            if kind=="scan" and v3_pool_contract.GRANTS <= scopes:
                entry["private_pool"] = dict(max_symbols=v3_pool_contract.MAX_POOL,
                    mode="symbols only, closed factors, no live quotes, same-request cursor")
            if kind in v3_scenes.OPTIONS:
                option, grants, note = v3_scenes.OPTIONS[kind]
                if grants <= scopes:
                    entry["optional_join"] = {option:note}
            catalog["enabled_tools"].append(entry)
    from mcp_server import v3_research_contract as study
    for name in study.TOOLS:
        kinds = study.visible(name,scopes)
        if kinds:
            catalog["enabled_tools"].append(dict(name=name,data=kinds,source="verified closed website caches",
                                                 limits=[study.NOTES[k] for k in kinds]))
    from mcp_server import v3_signal_contract as signals
    for name,kind in signals.TOOLS.items():
        if signals.required({"kind":kind}) <= scopes:
            catalog["enabled_tools"].append(dict(name=name,data=kind,
                source="verified website cache" if kind=="diagnose" else "sampled website L1 + prior close",
                limits="named A shares only, latest closed day" if kind=="diagnose" else "continuous trading only, provisional"))
    from mcp_server import theme_contract as themes
    if themes.BASE <= scopes:
        catalog["enabled_tools"].append(dict(name=themes.TOOL, data="live price breadth",
            source="Web L1 plus verified weekly membership",
            limits=dict(groups=5, stocks=5 if themes.DETAIL <= scopes else 0, flow=False)))
    from mcp_server import macro_liquidity as macro
    if macro.GRANT in scopes:
        catalog["enabled_tools"].append(dict(name=macro.TOOL, data=list(macro.FIELDS),
            source="Web macro_daily · read_liquidity", limits=macro.NOTE))
    catalog["not_enabled"] = pending
    catalog["v1_scopes"] = sorted(scopes)
    return catalog
