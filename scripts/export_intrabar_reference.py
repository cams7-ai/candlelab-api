"""Freeze minute inputs and hourly intrabar annex OHLC; never import app kernels."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report-root", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
root = args.report_root
source = root / "data/BTCUSDT-1m-intrabarras.json.gz"
parent = root / "data/BTCUSDT-1h-calculo.json.gz"
data = json.load(gzip.open(source, "rt"))[:1500]
hourly = {r[0]: r for r in json.load(gzip.open(parent, "rt"))}
assert len(data) == 1500 and data[0][0] % 86400000 == 0
assert all(
    r[6] == r[0] + 59999 and (not i or r[0] == data[i - 1][0] + 60000) for i, r in enumerate(data)
)
# Reconcile full minute aggregates to real parent OHLC/base volume independently.
for start in range(0, len(data), 60):
    rows = data[start : start + 60]
    h = hourly[rows[0][0]]
    observed = [
        float(rows[0][1]),
        max(float(r[2]) for r in rows),
        min(float(r[3]) for r in rows),
        float(rows[-1][4]),
    ]
    assert observed == [float(h[i]) for i in [1, 2, 3, 4]]
    assert abs(sum(float(r[5]) for r in rows) - float(h[5])) < 1e-4
cases = []
for key, num, fields in [
    ("UP_DOWN_INTRABAR@1", 116, ["up", "down"]),
    ("VOLUME_DELTA_INTRABAR@1", 120, ["open", "high", "low", "close"]),
    ("CVD_INTRABAR@1", 34, ["open", "high", "low", "close"]),
]:
    path = next((root / "calculos").glob(f"{num:03d}-*-completo.json.gz"))
    annex = json.load(gzip.open(path, "rt"))
    lookup = {t: i for i, t in enumerate(annex["open_time_ms"])}
    series = {field: [None] * len(data) for field in fields + ["bar_open_time_ms"]}
    source_series = (
        dict(zip(fields, annex["series"].values())) if num == 116 else annex["details"]["ohlc"]
    )
    for i in range(59, len(data), 60):
        stamp = data[i - 59][0]
        j = lookup[stamp]
        for field in fields:
            assert source_series[field][j] is not None
            series[field][i] = source_series[field][j]
        series["bar_open_time_ms"][i] = stamp
    cases.append(
        dict(
            id=key,
            report_id=num,
            source_file=str(path.relative_to(root)),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            series=series,
            complete_bars=len(data) // 60,
        )
    )
args.output.write_text(
    json.dumps(
        dict(
            source="Independent 1m input and 1h report annex OHLC, aligned to aggregate closing minutes; no app kernels.",
            source_file=str(source.relative_to(root)),
            source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            parent_source_file=str(parent.relative_to(root)),
            parent_sha256=hashlib.sha256(parent.read_bytes()).hexdigest(),
            candles=data,
            cases=cases,
        ),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    + "\n"
)
print(
    len(cases),
    "independent cases /",
    len(data),
    "minutes /",
    len(data) // 60,
    "reconciled hourly bars",
)
