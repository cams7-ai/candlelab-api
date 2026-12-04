"""Freeze the previous UTC day and independent profile annex; no app imports."""

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report-root", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
source = args.report_root / "data/BTCUSDT-1m-intrabarras.json.gz"
annex = next((args.report_root / "calculos").glob("013-*-completo.json.gz"))
report = json.loads(gzip.decompress(annex.read_bytes()))
profile = report["details"]["profile"]
start = (
    int(datetime.fromisoformat(profile["source_day_utc"]).replace(tzinfo=timezone.utc).timestamp())
    * 1000
)
rows = [
    r
    for r in json.loads(gzip.decompress(source.read_bytes()))
    if start <= r[0] < start + 86400000 + 7200000
]
assert len(rows) == 1560
assert all(
    r[6] == r[0] + 59999 and (not i or r[0] == rows[i - 1][0] + 60000) for i, r in enumerate(rows)
)
fields = {
    "poc": "POC aprox.",
    "val": "VAL aprox.",
    "vah": "VAH aprox.",
    "previous_high": "High dia anterior",
    "previous_low": "Low dia anterior",
}
expected = {
    field: next(v for v in report["series"][label] if v is not None)
    for field, label in fields.items()
}
expected["profile_day_time_ms"] = start
result = dict(
    report_id=13,
    reference_type="ANNEX_PRIOR_COMPLETE_UTC_DAY_MINUTE_HLC3_VOLUME_ESTIMATE",
    sources=[
        dict(
            file=str(p.relative_to(args.report_root)),
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in (source, annex)
    ],
    candles=rows,
    expected=expected,
    profile=profile,
)
args.output.write_bytes(
    gzip.compress(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
)
