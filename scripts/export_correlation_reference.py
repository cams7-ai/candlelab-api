"""Freeze synchronized BTC/ETH candles and annex 033; no application imports."""

import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
from statistics import correlation

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report-root", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
paths = [
    args.report_root / name
    for name in (
        "data/BTCUSDT-1h-calculo.json.gz",
        "data/ETHUSDT-1h-comparacao.json.gz",
        "calculos/033-correlation-coefficient-completo.json.gz",
    )
]
btc, eth, annex = [json.loads(gzip.decompress(p.read_bytes())) for p in paths]
assert [r[0] for r in btc] == [r[0] for r in eth] == annex["open_time_ms"]
assert [r[6] for r in btc] == [r[6] for r in eth]
expected = next(iter(annex["series"].values()))
a = [float(btc[i][4]) / float(btc[i - 1][4]) - 1 for i in range(1, len(btc))]
b = [float(eth[i][4]) / float(eth[i - 1][4]) - 1 for i in range(1, len(eth))]
for i in range(30, len(btc)):
    assert math.isclose(
        correlation(a[i - 30 : i], b[i - 30 : i]), expected[i], rel_tol=1e-10, abs_tol=1e-10
    )
length = 1230
result = dict(
    report_id=33,
    period=30,
    returns_lag=1,
    comparison_symbol="ETHUSDT",
    reference_type="ANNEX_PEARSON_RETURNS_30_TIMESTAMP_ALIGNED_RESET_WARMUP_30_BARS",
    sources=[
        dict(
            file=str(p.relative_to(args.report_root)),
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in paths
    ],
    candles=btc[-length:],
    comparison=[dict(open_time_ms=r[0], close_time_ms=r[6], close=r[4]) for r in eth[-length:]],
    expected=[None] * 30 + expected[-1200:],
)
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_bytes(
    gzip.compress(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
)
print(f"1230 paired candles, 1200 annex comparisons, final={expected[-1]}")
