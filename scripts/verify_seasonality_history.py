"""Offline audit of historical monthly samples under the current candle contract.

The archive has gaps and malformed close times. Reject malformed rows and exclude
those entire months from the annex comparison. This is not an import/migration and
does not relax the public contiguous-dataset contract.
"""

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, stdev
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from candlelab.domain.candles import parse_candles  # noqa: E402
from candlelab.domain.errors import AppError  # noqa: E402
from candlelab.domain.indicators.runtime import IndicatorGraph  # noqa: E402

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report-root", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
source = args.report_root / "data/BTCUSDT-1h-historico-klines.json.gz"
annex = next((args.report_root / "calculos").glob("101-*-completo.json.gz"))
rows = json.loads(gzip.decompress(source.read_bytes()))
details = json.loads(gzip.decompress(annex.read_bytes()))["details"]
graph = IndicatorGraph()
rejected = []
invalid_months = set()
for index, row in enumerate(rows):
    try:
        candle = parse_candles([row], "1h", 1)[0]
    except AppError as error:
        month = datetime.fromtimestamp(row[0] // 1000, timezone.utc).strftime("%Y-%m")
        invalid_months.add(month)
        rejected.append(dict(index=index, month=month, reason=str(error)))
        continue
    result = graph.read("SEASONALITY_CALENDAR@1", {}, candle)
expected = []
for month in range(1, 13):
    values = [
        s["return_pct"]
        for s in details["samples"]
        if s["calendar_month"] == month and s["month"] not in invalid_months
    ]
    case = dict(
        calendar_month=month,
        sample_count=len(values),
        mean_return_pct=mean(values) if values else None,
        stddev_sample_pct=stdev(values) if len(values) > 1 else None,
    )
    expected.append(case)
    for metric in ("sample_count", "mean_return_pct", "stddev_sample_pct"):
        actual = result[f"m{month:02d}_{metric}"]
        if case[metric] is None:
            assert actual is None
        else:
            assert actual is not None and math.isclose(
                float(actual), case[metric], rel_tol=1e-9, abs_tol=1e-8
            ), (case, metric, actual)
args.output.write_text(
    json.dumps(
        dict(
            rows=len(rows),
            gaps=sum(b[0] - a[0] != 3600000 for a, b in zip(rows, rows[1:])),
            public_import_policy="UNCHANGED_REJECT_GAPS_AND_INVALID_CLOSE_TIMES",
            rejected_rows=rejected,
            excluded_months=sorted(invalid_months),
            sources=[
                dict(
                    file=str(p.relative_to(args.report_root)),
                    sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                )
                for p in (source, annex)
            ],
            matched_calendar_months=12,
            comparison="ANNEX_SAMPLES_FILTERED_TO_COMPLETE_MONTHS_WITH_VALID_CANDLES",
            actual={k: str(v) if v is not None else None for k, v in result.items()},
            expected=expected,
            original_annex_statistics=details["statistics"],
        ),
        indent=2,
    )
    + "\n"
)
print(
    "Matched 12 strict monthly groups;", len(rows), "source rows;", len(rejected), "rejected rows"
)
