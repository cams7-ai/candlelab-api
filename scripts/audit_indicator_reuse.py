"""Read-only structural audit; semantic differences still require code review.

Reports repeated calculation subtrees across indicator modules, ignoring variable
names but preserving attributes, constants and operator order. Schema validation,
single arithmetic operations and adapters are outside this clone criterion.
"""

import ast
from collections import defaultdict
import json
from pathlib import Path


class Normalize(ast.NodeTransformer):
    def visit_Name(self, node):
        builtins = {"sum", "max", "min", "abs", "len", "range", "enumerate", "zip", "self"}
        name = (
            "Decimal"
            if node.id in {"D", "Decimal"}
            else node.id
            if node.id in builtins
            else "value"
        )
        return ast.copy_location(ast.Name(id=name, ctx=node.ctx), node)


def audit(root):
    groups = defaultdict(list)
    modules = sorted(root.glob("*.py"))
    for path in modules:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.BinOp, ast.IfExp, ast.If, ast.FunctionDef)):
                continue
            if isinstance(node, ast.FunctionDef) and node.name != "update":
                continue
            children = list(ast.walk(node))
            operations = sum(
                isinstance(child, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow))
                for child in children
            )
            if len(children) < 20 or operations < 3:
                continue
            normalized = Normalize().visit(ast.parse(ast.unparse(node)))
            groups[ast.dump(normalized, include_attributes=False)].append(
                {"file": path.name, "line": node.lineno, "nodes": len(children)}
            )
    duplicates = [items for items in groups.values() if len({item["file"] for item in items}) > 1]
    duplicates.sort(key=lambda items: (-items[0]["nodes"], items[0]["file"], items[0]["line"]))
    return {"modules_reviewed": len(modules), "duplicate_calculation_blocks": duplicates}


if __name__ == "__main__":
    report = audit(Path(__file__).resolve().parents[1] / "candlelab/domain/indicators")
    print(json.dumps(report, indent=2))
    raise SystemExit(bool(report["duplicate_calculation_blocks"]))
