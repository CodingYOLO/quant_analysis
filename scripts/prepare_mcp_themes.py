"""Build an isolated Web router from its audited baseline. Local only, no deployment."""
from hashlib import sha256

if __package__:
    from . import prepare_mcp_v2 as previous
else:
    import prepare_mcp_v2 as previous

ROUTER = previous.ROUTER
ROOT = previous.ROOT


def assemble():
    source = previous.assemble()[ROUTER]
    if sha256(source).hexdigest() != previous.TARGET[ROUTER]:
        raise ValueError("Unexpected router baseline")
    anchor = '            if set(scope) & {"close_industry", "close_concept", "close_flow"}:'
    branch = ('            if "theme_focus" in scope:\n'
              '                from mcp_server.theme_route import serve\n'
              '                return await serve(request, scope, active, guarded, throttle)\n')
    raw = previous.patch(source, anchor, branch+anchor)
    if sha256(raw).hexdigest() != "46b4128ee9127af01a2e4847c14f182a27d376991e18efe79611ea258c4c61f6":
        raise ValueError("Review candidate router before staging")
    compile(raw, ROUTER, "exec")
    return raw


if __name__ == "__main__":
    print("Local only. Inactive until reviewed and independently released.")
    print(ROUTER, sha256(assemble()).hexdigest())
