"""Freeze annexes and independent stdlib OLS/UTC masks; never import app kernels."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
from statistics import linear_regression, pstdev

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report-root", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
root = args.report_root
source = root / "data/BTCUSDT-1h-calculo.json.gz"
all_rows = json.load(gzip.open(source, "rt"))
data = all_rows[:300]
assert all(
    r[6] == r[0] + 3599999 and (not i or r[0] == data[i - 1][0] + 3600000)
    for i, r in enumerate(data)
)
cases = []
for key, num, names in [
    ("MA_CROSS@1", 64, ["fast", "slow"]),
    ("MA_RIBBON@1", 65, ["short", "medium", "long", "longest"]),
    ("RELATIVE_VOLUME_TIME@1", 92, ["value"]),
    ("WILLIAMS_FRACTAL@1", 125, ["high", "low"]),
    ("UTC_SESSIONS@1", 110, []),
    ("ROLLING_REGRESSION_CHANNEL@1", 57, []),
]:
    path = next((root / "calculos").glob(f"{num:03d}-*-completo.json.gz"))
    annex = json.load(gzip.open(path, "rt"))
    assert annex["open_time_ms"][:300] == [r[0] for r in data]
    series = {name: values[:300] for name, values in zip(names, annex["series"].values())}
    case = dict(
        id=key,
        report_id=num,
        source_file=str(path.relative_to(root)),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        series=series,
        reference_type="annex",
    )
    if num == 64:
        series["crossing"] = [None if i < 20 else 0 for i in range(300)]
        for event in annex["events"]:
            if event["confirmation_index"] < 300:
                series["crossing"][event["confirmation_index"]] = (
                    1 if event["direction"] == "bullish" else -1
                )
    elif num == 125:
        series["pivot_time_ms"] = [None] * 300
        for event in annex["events"]:
            if event["confirmation_index"] < 300:
                series["pivot_time_ms"][event["confirmation_index"]] = data[event["pivot_index"]][0]
    elif num == 110:
        case["reference_type"] = "UTC masks from annex session configuration"
        windows = annex["parameters"]["specific"]["sessions"]
        for name, (start, end) in zip(["active_a", "active_b"], windows):
            series[name] = [int(start * 3600000 <= r[0] % 86400000 < end * 3600000) for r in data]
    elif num == 57:
        case["reference_type"] = "independent stdlib rolling OLS; annex final endpoint only"
        series.update({name: [None] * 300 for name in ["mean", "upper", "lower"]})
        for i in range(119, 300):
            prices = [float(r[4]) for r in data[i - 119 : i + 1]]
            slope, intercept = linear_regression(range(120), prices)
            deviation = pstdev([price - (intercept + slope * j) for j, price in enumerate(prices)])
            endpoint = intercept + slope * 119
            for name, value in [
                ("mean", endpoint),
                ("upper", endpoint + 2 * deviation),
                ("lower", endpoint - 2 * deviation),
            ]:
                series[name][i] = value
        case["tail_candles"] = all_rows[-120:]
        case["tail_expected"] = {
            name: values[-1]
            for name, values in zip(["mean", "upper", "lower"], annex["series"].values())
        }
    cases.append(case)
args.output.write_text(
    json.dumps(
        dict(
            source="Independent local annexes, events, UTC session configuration and stdlib OLS; no app kernels.",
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
print(len(cases), "independent reference cases")
