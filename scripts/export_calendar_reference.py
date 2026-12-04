"""Freeze monthly annex samples and candles; no application imports/calculations."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
from statistics import mean, stdev

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report-root", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
source = args.report_root / "data/BTCUSDT-1h-historico-klines.json.gz"
annex = next((args.report_root / "calculos").glob("101-*-completo.json.gz"))
rows = json.loads(gzip.decompress(source.read_bytes()))
from datetime import datetime, timezone  # noqa: E402


def ms(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()) * 1000


start, end = ms("2025-01-01"), ms("2026-03-01")
data = [r for r in rows if start <= r[0] < end]
assert len(data) == (end - start) // 3600000
assert all(
    r[6] == r[0] + 3599999 and (not i or r[0] == data[i - 1][0] + 3600000)
    for i, r in enumerate(data)
)
details = json.loads(gzip.decompress(annex.read_bytes()))["details"]
samples = [s for s in details["samples"] if "2025-01" <= s["month"] <= "2026-02"]
assert len(samples) == 14
cases = []
for month in (1, 2):
    selected = [s for s in samples if s["calendar_month"] == month]
    values = [s["return_pct"] for s in selected]
    assert len(values) == 2
    cases.append(
        dict(
            month=month,
            samples=selected,
            mean_return_pct=mean(values),
            stddev_sample_pct=stdev(values),
        )
    )
calendar_cases = []
for month in range(1, 13):
    values = [s["return_pct"] for s in samples if s["calendar_month"] == month]
    calendar_cases.append(
        dict(
            month=month,
            sample_count=len(values),
            mean_return_pct=mean(values) if values else None,
            stddev_sample_pct=stdev(values) if len(values) > 1 else None,
        )
    )
result = dict(
    report_id=101,
    reference_type="ANNEX_MONTHLY_SAMPLES_SELECTED_CONTIGUOUS_HISTORY",
    sources=[
        dict(
            file=str(p.relative_to(args.report_root)),
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in (source, annex)
    ],
    candles=data,
    cases=cases,
    calendar_cases=calendar_cases,
)
args.output.write_bytes(
    gzip.compress(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
)
