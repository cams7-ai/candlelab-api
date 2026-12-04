"""Aggregate existing real minute fixture with independent Decimal arithmetic."""

import argparse
import gzip
import json
import hashlib
from pathlib import Path
from decimal import Decimal as D

p = argparse.ArgumentParser()
p.add_argument("--source", type=Path, required=True)
p.add_argument("--output", type=Path, required=True)
a = p.parse_args()
raw = a.source.read_bytes()
source = json.loads(raw)
groups = {}
for c in source["candles"]:
    groups.setdefault(c[0] // 3600000, []).append(c)
primary = []
minutes = []
for bucket, group in groups.items():
    if len(group) != 60 or group[0][0] != bucket * 3600000:
        continue
    first, last = group[0], group[-1]
    minutes.extend(group)
    primary.append(
        [
            first[0],
            first[1],
            max((r[2] for r in group), key=D),
            min((r[3] for r in group), key=D),
            last[4],
            str(sum(D(r[5]) for r in group)),
            last[6],
            str(sum(D(r[7]) for r in group)),
            sum(r[8] for r in group),
            str(sum(D(r[9]) for r in group)),
            str(sum(D(r[10]) for r in group)),
            "0",
        ]
    )
a.output.write_bytes(
    gzip.compress(
        json.dumps(
            dict(
                source_file=a.source.name,
                source_sha256=hashlib.sha256(raw).hexdigest(),
                candles=minutes,
                primary=primary,
            ),
            separators=(",", ":"),
        ).encode(),
        mtime=0,
    )
)
