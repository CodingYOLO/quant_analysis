"""Website additions must be classified, including routes outside main.py."""
import ast
import re
from pathlib import Path


def test_documented_routes_and_presets():
    root = Path(__file__).resolve().parents[1]
    doc = (root / "docs/MCP_DATA_CAPABILITY_AUDIT_20261221.md").read_text(encoding="utf-8")
    matrix = doc.split("### 选股能力细目")[0]
    entries = {(prefix.strip() or "GET", path) for prefix, path in
               re.findall(r"(POST |PUT |PATCH |DELETE |GET )?`(/[^`]*)`", matrix)}
    expected = set()
    for path, prefix in (("app/web/main.py", ""), ("app/web/share.py", ""),
                         ("guba_audit/router.py", "/guba-audit")):
        tree = ast.parse((root / path).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            for decorator in getattr(node, "decorator_list", ()):
                if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
                    method = decorator.func.attr.upper()
                    if method in {"GET", "POST", "PATCH", "PUT", "DELETE"}:
                        expected.add((method, prefix + ast.literal_eval(decorator.args[0])))
    assert expected == entries
    html = (root / "app/web/templates/screener.html").read_text(encoding="utf-8")
    presets = set(re.findall(r'id="preset-([a-z0-9_-]+)"', html))
    assert presets == set(re.findall(r"^\| ([a-z][a-z0-9_-]*) \|", doc.split("## 八个真实场景")[0], re.M))


def test_pool_route_is_separate_from_the_deployed_business_inventory():
    from mcp_server.v3_pool_contract import PATH
    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root / "mcp_server/v3_pool.py").read_text(encoding="utf-8"))
    routes = [(dec.func.attr.upper(), "/api/mcp"+ast.literal_eval(dec.args[0]))
              for fn in ast.walk(tree) if isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef))
              for dec in fn.decorator_list if isinstance(dec,ast.Call) and isinstance(dec.func,ast.Attribute)]
    assert routes == [("GET",PATH)]
    plan = (root / "docs/MCP_V3_RESEARCH.md").read_text(encoding="utf-8")
    assert f"GET `{PATH}`" in plan


def test_reviewed_studies_delta_has_one_authenticated_get():
    from mcp_server.v3_research_contract import PATH
    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root / "mcp_server/v3_research.py").read_text(encoding="utf-8"))
    routes = [(dec.func.attr.upper(), "/api/mcp"+ast.literal_eval(dec.args[0]))
              for fn in ast.walk(tree) if isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef))
              for dec in fn.decorator_list if isinstance(dec,ast.Call) and isinstance(dec.func,ast.Attribute)]
    assert routes == [("GET",PATH)]
    plan = (root / "docs/MCP_V3_RESEARCH.md").read_text(encoding="utf-8")
    assert f"GET `{PATH}`" in plan
