"""Freeze the ratio annex and independent integer body counts, without app imports."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report-root", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
source = args.report_root / "data/BTCUSDT-1h-calculo.json.gz"
annex = next((args.report_root / "calculos").glob("005-*-completo.json.gz"))
rows = json.loads(gzip.decompress(source.read_bytes()))[:1200]
report = json.loads(gzip.decompress(annex.read_bytes()))
assert len(rows) == 1200 and report["open_time_ms"][:1200] == [r[0] for r in rows]
assert all(
    r[6] == r[0] + 3599999 and (not i or r[0] == rows[i - 1][0] + 3600000)
    for i, r in enumerate(rows)
)
from decimal import Decimal  # noqa: E402

series = {"value": next(iter(report["series"].values()))[:1200], "advances": [], "declines": []}
for i in range(len(rows)):
    window = rows[max(0, i - 19) : i + 1]
    for field, sign in [("advances", 1), ("declines", -1)]:
        count = sum(
            (Decimal(r[4]) > Decimal(r[1])) - (Decimal(r[4]) < Decimal(r[1])) == sign
            for r in window
        )
        series[field].append(count if i >= 19 else None)
result = dict(
    report_id=5,
    id="ADVANCE_DECLINE_BARS@1",
    reference_type="ANNEX_RATIO_AND_INDEPENDENT_BODY_COUNTS",
    sources=[
        dict(
            file=str(p.relative_to(args.report_root)),
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in (source, annex)
    ],
    candles=rows,
    series=series,
)
args.output.write_bytes(
    gzip.compress(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
)
