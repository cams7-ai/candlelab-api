"""Freeze annex values/events and independent causal projections; no app imports."""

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
all_rows = json.load(gzip.open(source, "rt"))
data = all_rows[:1200]
assert all(
    r[6] == r[0] + 3599999 and (not i or r[0] == data[i - 1][0] + 3600000)
    for i, r in enumerate(data)
)


def annex(num):
    path = next((root / "calculos").glob(f"{num:03d}-*-completo.json.gz"))
    content = json.load(gzip.open(path, "rt"))
    return path, content


pivot_path, pivots = annex(77)
events = pivots["events"]
assert events == sorted(events, key=lambda e: (e["confirmation_index"], e["type"]))
columns = {
    11: ["r_1000", "r_1272", "r_1618", "a_time_ms", "b_time_ms", "c_time_ms"],
    12: ["r_0382", "r_0500", "r_0618", "b_time_ms", "c_time_ms"],
    14: ["median", "parallel_b", "parallel_c", "a_time_ms", "b_time_ms", "c_time_ms"],
    15: ["value", "first_time_ms", "second_time_ms"],
}
series = {num: {field: [None] * len(data) for field in fields} for num, fields in columns.items()}
altern = []
lows = []
position = 0
for i in range(len(data)):
    while position < len(events) and events[position]["confirmation_index"] == i:
        e = events[position]
        position += 1
        if e["type"] == "low":
            lows = (lows + [e])[-2:]
        if not altern or e["type"] != altern[-1]["type"]:
            altern = (altern + [e])[-3:]
        elif (
            e["price"] > altern[-1]["price"]
            if e["type"] == "high"
            else e["price"] < altern[-1]["price"]
        ):
            altern[-1] = e
    values = {num: {} for num in columns}
    if len(lows) == 2:
        a, b = lows
        values[15] = dict(
            value=a["price"]
            + (b["price"] - a["price"])
            * (i - a["pivot_index"])
            / (b["pivot_index"] - a["pivot_index"]),
            first_time_ms=all_rows[a["pivot_index"]][0],
            second_time_ms=all_rows[b["pivot_index"]][0],
        )
    if len(altern) == 3:
        a, b, c = altern
        times = dict(
            a_time_ms=all_rows[a["pivot_index"]][0],
            b_time_ms=all_rows[b["pivot_index"]][0],
            c_time_ms=all_rows[c["pivot_index"]][0],
        )
        values[11] = dict(
            zip(
                columns[11][:3],
                [c["price"] + r * (b["price"] - a["price"]) for r in [1, 1.272, 1.618]],
            ),
            **times,
        )
        values[12] = dict(
            zip(
                columns[12][:3],
                [c["price"] - r * (c["price"] - b["price"]) for r in [0.382, 0.5, 0.618]],
            ),
            b_time_ms=times["b_time_ms"],
            c_time_ms=times["c_time_ms"],
        )
        denominator = (b["pivot_index"] + c["pivot_index"]) / 2 - a["pivot_index"]
        if denominator:
            slope = ((b["price"] + c["price"]) / 2 - a["price"]) / denominator
            values[14] = dict(
                zip(
                    columns[14][:3],
                    [point["price"] + slope * (i - point["pivot_index"]) for point in [a, b, c]],
                ),
                **times,
            )
    for num, fields in values.items():
        for field, value in fields.items():
            series[num][field][i] = value
cases = []
for key, num in [
    ("PIVOT_FIB_EXTENSION@1", 11),
    ("PIVOT_FIB_RETRACEMENT@1", 12),
    ("PIVOT_PITCHFORK@1", 14),
    ("PIVOT_TRENDLINE@1", 15),
    ("CHOP_ZONE@1", 29),
    ("RANGE_GAPS@1", 46),
]:
    path, content = annex(num)
    assert content["open_time_ms"][: len(data)] == [r[0] for r in data]
    case = dict(
        id=key,
        report_id=num,
        source_file=str(path.relative_to(root)),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    if num in columns:
        case["reference_type"] = (
            "independent online projections from report pivot events; retrospective annex final endpoint"
        )
        case["series"] = series[num]
        price_fields = columns[num][:1] if num == 15 else columns[num][:3]
        case["tail_expected"] = {
            field: values[-1] for field, values in zip(price_fields, content["series"].values())
        }
        anchors = content["details"]["anchors"]
        assert all(a["pivot_index"] >= len(all_rows) - 300 + 3 for a in anchors)
        time_fields = (
            ["first_time_ms", "second_time_ms"]
            if num == 15
            else ["a_time_ms", "b_time_ms", "c_time_ms"]
        )
        for field, a in zip(time_fields, anchors):
            if field in columns[num]:
                case["tail_expected"][field] = all_rows[a["pivot_index"]][0]
    elif num == 29:
        values = list(content["series"].values())[0][: len(data)]
        case["reference_type"] = "annex slope series and threshold states"
        case["series"] = dict(
            value=values,
            zone=[None if v is None else 1 if v > 0.1 else -1 if v < -0.1 else 0 for v in values],
        )
    else:
        case["reference_type"] = "annex range gap events"
        case["series"] = dict(
            lower=[None] * len(data),
            upper=[None] * len(data),
            direction=[None] + [0] * (len(data) - 1),
        )
        for e in content["events"]:
            i = e["index"]
            if i < len(data):
                for field in ["lower", "upper"]:
                    case["series"][field][i] = e[field]
                case["series"]["direction"][i] = 1 if e["direction"] == "up" else -1
        assert len(content["events"]) == 1
        e = content["events"][0]
        case["event_candles"] = all_rows[e["index"] - 1 : e["index"] + 1]
        case["event_expected"] = dict(
            lower=e["lower"], upper=e["upper"], direction=1 if e["direction"] == "up" else -1
        )
    cases.append(case)
args.output.write_text(
    json.dumps(
        dict(
            source="Report pivot events, geometric annex endpoints and slope/gap annexes; no app kernel imports.",
            source_file=str(source.relative_to(root)),
            source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            pivot_source_file=str(pivot_path.relative_to(root)),
            pivot_source_sha256=hashlib.sha256(pivot_path.read_bytes()).hexdigest(),
            candles=data,
            tail_candles=all_rows[-300:],
            cases=cases,
        ),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    + "\n"
)
print(len(cases), "independent cases /", len(data), "prefix candles + 300 final-window candles")
