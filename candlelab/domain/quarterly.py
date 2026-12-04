"""Pure UTC quarter grouping and immutable auxiliary snapshot slicing."""

from datetime import datetime, timezone
import json


def quarter(c):
    date = datetime.fromtimestamp(c.open_time_ms / 1000, timezone.utc)
    return date.year, (date.month - 1) // 3 + 1


def slice_auxiliary(value, times):
    """Copy nested snapshots, preserving original source timestamps and model training dates."""
    if isinstance(value, list):
        return [slice_auxiliary(item, times) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key == "auxiliary_json":
            result[key] = json.dumps(
                [row for row in json.loads(item) if row["open_time_ms"] in times],
                separators=(",", ":"),
                sort_keys=True,
            )
        elif key in {"definition_json", "members_json"}:
            result[key] = json.dumps(
                slice_auxiliary(json.loads(item), times), separators=(",", ":"), sort_keys=True
            )
        else:
            result[key] = slice_auxiliary(item, times)
    return result
