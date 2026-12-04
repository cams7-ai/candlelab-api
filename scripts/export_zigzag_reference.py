"""Freeze independent pivot events and reconstruct the annex Zigzag online, no app imports."""

import argparse
import gzip
import hashlib
import json
from fractions import Fraction
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report-root", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
source = args.report_root / "data/BTCUSDT-1h-calculo.json.gz"
pivots = next((args.report_root / "calculos").glob("077-*-completo.json.gz"))
zigzag = next((args.report_root / "calculos").glob("126-*-completo.json.gz"))
rows = json.loads(gzip.decompress(source.read_bytes()))[:1200]
events = json.loads(gzip.decompress(pivots.read_bytes()))["events"]
retrospective = json.loads(gzip.decompress(zigzag.read_bytes()))["details"]["zigzag"]
assert len(rows) == 1200 and all(
    r[6] == r[0] + 3599999 and (not i or r[0] == rows[i - 1][0] + 3600000)
    for i, r in enumerate(rows)
)
fields = ("value", "previous", "high", "low", "side", "pivot_time_ms", "previous_time_ms")
series = {field: [] for field in fields}
anchors = []
position = 0
accepted = []
for i in range(len(rows)):
    pulses = {"high": None, "low": None}
    while position < len(events) and events[position]["confirmation_index"] == i:
        event = events[position]
        position += 1
        candidate = dict(event)
        if not anchors:
            anchors.append(candidate)
        elif candidate["type"] == anchors[-1]["type"]:
            better = (
                candidate["price"] > anchors[-1]["price"]
                if candidate["type"] == "high"
                else candidate["price"] < anchors[-1]["price"]
            )
            if not better:
                continue
            anchors[-1] = candidate
        elif abs(
            Fraction(str(candidate["price"])) / Fraction(str(anchors[-1]["price"])) - 1
        ) >= Fraction(2, 100):
            anchors.append(candidate)
        else:
            continue
        pulses[candidate["type"]] = candidate["price"]
        accepted.append(candidate)
    latest = anchors[-1] if anchors else None
    previous = anchors[-2] if len(anchors) > 1 else None
    result = dict(
        value=latest["price"] if latest else None,
        previous=previous["price"] if previous else None,
        **pulses,
        side=(1 if latest["type"] == "high" else -1) if latest else None,
        pivot_time_ms=rows[latest["pivot_index"]][0] if latest else None,
        previous_time_ms=rows[previous["pivot_index"]][0] if previous else None,
    )
    for field in fields:
        series[field].append(result[field])
# Earlier finalized anchors must match the final drawing; the live endpoint may be replaced later.
assert anchors[:-1] == [
    e for e in retrospective if e["confirmation_index"] < anchors[-1]["confirmation_index"]
]
result = dict(
    report_id=126,
    id="ZIGZAG_CONFIRMED@1",
    reference_type="ANNEX_CONFIRMED_PIVOTS_INDEPENDENT_ONLINE_SELECTION_WITH_FINALIZED_DRAWING_CHECK",
    sources=[
        dict(
            file=str(p.relative_to(args.report_root)),
            sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in (source, pivots, zigzag)
    ],
    candles=rows,
    series=series,
    accepted_events=accepted,
    final_anchors=anchors,
)
args.output.write_bytes(
    gzip.compress(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
)
