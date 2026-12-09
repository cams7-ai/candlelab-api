"""Read-only structural audit of strategy, risk and execution calculations.

Finds repeated expressions or adjacent statement pairs with >=20 AST nodes and
>=2 arithmetic operations, within or across modules. Local identifiers are alpha
normalized; attributes, call targets, constants and operator order are retained.
This criterion is not a proof of semantic equivalence or absence of every clone.
"""

import ast
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path

MODULES = (
    "strategies",
    "strategy_rules",
    "strategy_features",
    "strategy_types",
    "strategy_aliases",
    "components",
    "individual_rules",
    "tutorial",
    "tutorial_data",
    "tutorial_catalog",
    "rule_updates",
    "report_strategies",
    "report_stop_strategies",
    "report_final_strategies",
    "risk",
    "orders",
    "stop_orders",
    "portfolio",
    "engine",
    "external_engine",
    "protected_engine",
    "execution_profile",
    "combinations",
    "order_composition",
    "run_policies",
    "execution_events",
)


class Normalize(ast.NodeTransformer):
    def __init__(self):
        self.names = {}

    def visit_Name(self, node):
        name = (
            node.id
            if node.id == "self"
            else self.names.setdefault(node.id, f"value_{len(self.names)}")
        )
        return ast.copy_location(ast.Name(id=name, ctx=node.ctx), node)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name):
            if node.func.id in {"D", "Decimal"}:
                node.func.id = "Decimal"
        else:
            node.func = self.visit(node.func)
        node.args = [self.visit(item) for item in node.args]
        node.keywords = [self.visit(item) for item in node.keywords]
        return node


def candidates(tree):
    for parent in ast.walk(tree):
        if isinstance(parent, (ast.BinOp, ast.IfExp, ast.Call)):
            yield parent
        for value in vars(parent).values():
            if isinstance(value, list) and value and all(isinstance(n, ast.stmt) for n in value):
                for index in range(len(value) - 1):
                    yield ast.Module(body=value[index : index + 2], type_ignores=[])


def audit(paths):
    groups = defaultdict(list)
    modules = sorted(paths)
    for path in modules:
        for node in candidates(ast.parse(path.read_text())):
            children = list(ast.walk(node))
            operations = sum(
                isinstance(child, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.FloorDiv))
                for child in children
            )
            if len(children) < 20 or operations < 2:
                continue
            line = node.body[0].lineno if isinstance(node, ast.Module) else node.lineno
            key = ast.dump(Normalize().visit(deepcopy(node)), include_attributes=False)
            location = {"file": path.name, "line": line, "nodes": len(children)}
            if not any(item["file"] == path.name and item["line"] == line for item in groups[key]):
                groups[key].append(location)
    duplicates = [items for items in groups.values() if len(items) > 1]
    duplicates.sort(key=lambda items: (-items[0]["nodes"], items[0]["file"], items[0]["line"]))
    return {"modules_reviewed": len(modules), "duplicate_calculation_blocks": duplicates}


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "candlelab/domain"
    report = audit([root / (name + ".py") for name in MODULES])
    print(json.dumps(report, indent=2))
    raise SystemExit(bool(report["duplicate_calculation_blocks"]))
