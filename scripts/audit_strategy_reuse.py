"""Read-only strategy catalog audit; equivalent defaults belong to aliases."""

import json
from collections import defaultdict
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from candlelab.domain.strategies import REGISTRY, catalog  # noqa: E402
from candlelab.domain.strategy_aliases import ALIASES  # noqa: E402
from candlelab.domain.report_stop_strategies import SPECS  # noqa: E402
from candlelab.domain.rule_updates import CORRECTED_RULES  # noqa: E402


def audit():
    items = catalog()
    groups = defaultdict(list)
    for identifier, spec in SPECS.items():
        groups[(spec.features, spec.plan, spec.outputs, spec.ready_fields)].append(identifier)
    duplicate_stops = [ids for ids in groups.values() if len(ids) > 1]
    families = defaultdict(list)
    for item in items:
        families[item["id"].split("@")[0]].append(item["id"])
    duplicate_families = [ids for ids in families.values() if len(ids) > 1]
    return {
        "canonical_strategies": len(items),
        "compatibility_aliases": {key: alias.target for key, alias in ALIASES.items()},
        "duplicate_ids": len(items) - len({item["id"] for item in items}),
        "aliases_registered": sorted(set(ALIASES) & set(REGISTRY)),
        "equivalent_stop_registrations": duplicate_stops,
        "duplicate_public_families": duplicate_families,
        "historical_rule_aliases": [kind + "@1" for kind in CORRECTED_RULES]
        + ["TV_TECHNICAL_RATINGS@1"],
    }


if __name__ == "__main__":
    report = audit()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(
        bool(
            report["duplicate_ids"]
            or report["aliases_registered"]
            or report["equivalent_stop_registrations"]
            or report["duplicate_public_families"]
        )
    )
