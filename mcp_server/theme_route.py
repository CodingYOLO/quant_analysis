"""Injected into the existing authenticated, shared-rate-limited research GET only."""
from fastapi import HTTPException
from mcp_server import batch_policy, theme_contract as wire

POLICY = batch_policy.PATH.with_name("mcp-themes.json")


async def serve(request, scope, active, guarded, throttle):
    params = request.query_params
    if (scope != ["theme_focus"] or set(params) != {"scope","industry","theme","order","stocks"}
            or len(params.multi_items()) != 5 or params["stocks"] not in ("0","1")):
        raise HTTPException(422, "Invalid theme request")
    try:
        options = wire.selection(dict(theme=params["theme"], industry=params["industry"],
                                      order=params["order"], with_stocks=params["stocks"]=="1"))
    except ValueError:
        raise HTTPException(422, "Invalid theme selection") from None
    selected = active()
    approved = batch_policy.read_scopes(wire.SCOPES, POLICY)
    if not wire.required(options) <= (selected | approved):
        raise HTTPException(403, "Theme scope disabled")
    throttle("research")
    from app.strategy.theme_focus_live import research
    body = await guarded(selected, research, options)
    if approved != batch_policy.read_scopes(wire.SCOPES, POLICY):
        raise HTTPException(503, "Theme policy changed")
    return body
