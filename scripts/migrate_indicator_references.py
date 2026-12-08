"""Audit by default; --apply adds verified canonical projections to history."""

import argparse
import json
from pathlib import Path

from candlelab.application.indicator_migration import migrate, rollback
from candlelab.config import Settings
from candlelab.infrastructure.store import MongoStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--rollback", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    store = MongoStore(Settings())
    try:
        report = (
            {"rolled_back": rollback(store)} if args.rollback else migrate(store, apply=args.apply)
        )
        if args.report:
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(
            json.dumps(
                {key: value for key, value in report.items() if key != "runs"},
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        if report.get("counts", {}).get("blocked") or report.get("counts", {}).get(
            "concurrent_change"
        ):
            raise SystemExit(2)
    finally:
        store.client.close()


if __name__ == "__main__":
    main()
