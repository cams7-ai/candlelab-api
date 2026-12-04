"""Freeze local annex series/events and independent prior-block levels; no app imports."""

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
source = root / "data/BTCUSDT-1h-calculo.json.gz"
data = json.load(gzip.open(source, "rt"))[:1200]
assert all(
    r[6] == r[0] + 3599999 and (not i or r[0] == data[i - 1][0] + 3600000)
    for i, r in enumerate(data)
)
cases = []
for key, num, fields in [
    ("UTC_BLOCK_PIVOT@1", 93, ["value"]),
    ("KNOXVILLE_DIVERGENCE@1", 94, ["oscillator"]),
    ("MISSED_PIVOT@1", 95, []),
    ("ROB_BOOKER_REVERSAL@1", 96, ["macd", "stoch_k"]),
    ("RSI_DIVERGENCE@1", 98, ["oscillator"]),
]:
    path = next((root / "calculos").glob(f"{num:03d}-*-completo.json.gz"))
    annex = json.load(gzip.open(path, "rt"))
    assert annex["open_time_ms"][: len(data)] == [r[0] for r in data]
    series = {name: values[: len(data)] for name, values in zip(fields, annex["series"].values())}
    case = dict(
        id=key,
        report_id=num,
        source_file=str(path.relative_to(root)),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        series=series,
        reference_type="annex series/events",
        event_count=sum(e["confirmation_index"] < len(data) for e in annex["events"]),
    )
    if num in [94, 98]:
        series.update(
            bullish=[0] * len(data), bearish=[0] * len(data), pivot_time_ms=[None] * len(data)
        )
        for e in annex["events"]:
            i = e["confirmation_index"]
            if i < len(data):
                series["bullish" if e["direction"] == "bullish" else "bearish"][i] = (
                    1 if e["direction"] == "bullish" else -1
                )
                series["pivot_time_ms"][i] = data[e["pivot_index"]][0]
    elif num == 96:
        series["condition"] = [None if k is None else 0 for k in series["stoch_k"]]
        for e in annex["events"]:
            if e["confirmation_index"] < len(data):
                series["condition"][e["confirmation_index"]] = (
                    1 if e["direction"] == "bullish" else -1
                )
    elif num == 95:
        case["reference_type"] = (
            "annex missed events plus independent previous complete UTC block HLC levels"
        )
        series.update(pivot=[None] * len(data), missed_pivot=[None] * len(data))
        for i, row in enumerate(data):
            start = (i // 24 - 1) * 24
            if start >= 0:
                previous = data[start : start + 24]
                assert previous[0][0] % 86400000 == 0 and len(previous) == 24
                series["pivot"][i] = (
                    max(float(r[2]) for r in previous)
                    + min(float(r[3]) for r in previous)
                    + float(previous[-1][4])
                ) / 3
        for e in annex["events"]:
            if e["confirmation_index"] < len(data):
                series["missed_pivot"][e["confirmation_index"]] = e["price"]
    cases.append(case)
args.output.write_text(
    json.dumps(
        dict(
            source="Independent local report annexes; no app calculation imports.",
            source_file=str(source.relative_to(root)),
            source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            candles=data,
            cases=cases,
        ),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    + "\n"
)
print(len(cases), "independent annex cases")
