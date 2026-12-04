"""Freeze real external sources and report annexes; no production imports."""

from datetime import datetime, timezone
import argparse
import gzip
import json
import hashlib
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--report-root", required=True, type=Path)
p.add_argument("--output", required=True, type=Path)
a = p.parse_args()


def read(name):
    raw = (a.report_root / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith(".gz") else raw)


btc = read("data/BTCUSDT-1h-calculo.json.gz")
universe = read("calculos/amplitude-universo-5-pares.json")
lunar = read("data/fases-lunares-efemerides.json")
oi = read("data/BTCUSDT-USD-M-open-interest.json")
print({k: type(v).__name__ for k, v in universe.items()})
print("OI first", oi[0])
annex = {
    str(i): read(
        next(
            str(p.relative_to(a.report_root))
            for p in (a.report_root / "calculos").glob(f"{i:03d}-*-completo.json.gz")
        )
    )
    for i in [3, 4, 35, 63, 74]
}
assert [r[0] for r in btc] == universe["open_time_ms"] == lunar["open_time_ms"]
rows = []
for i, c in enumerate(btc):
    rows.append(
        dict(
            open_time_ms=c[0],
            close_time_ms=c[6],
            assets={
                s: dict(
                    close=format(universe["close_prices"][j][i], ".8f"),
                    quote_volume=format(universe["quote_volumes_usdt"][j][i], ".8f"),
                )
                for j, s in enumerate(universe["symbol_order"])
            },
        )
    )

observations = [
    dict(
        observed_at_ms=int(
            datetime.fromisoformat(r["create_time"]).replace(tzinfo=timezone.utc).timestamp() * 1000
        ),
        quantity=format(__import__("decimal").Decimal(r["sum_open_interest"]).normalize(), "f"),
        value_usdt=format(
            __import__("decimal").Decimal(r["sum_open_interest_value"]).normalize(), "f"
        ),
    )
    for r in oi
]
result = dict(
    candles=btc,
    universe=universe["symbol_order"],
    breadth=rows,
    oi=observations,
    lunar=lunar,
    annex={
        key: dict(series=value["series"], details=value["details"]) for key, value in annex.items()
    },
    sources=[],
)
for path in [
    a.report_root / "data/BTCUSDT-1h-calculo.json.gz",
    a.report_root / "data/fases-lunares-efemerides.json",
    a.report_root / "data/BTCUSDT-USD-M-open-interest.json",
    a.report_root / "calculos/amplitude-universo-5-pares.json",
]:
    result["sources"].append(
        dict(
            file=str(path.relative_to(a.report_root)),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
    )
a.output.write_bytes(gzip.compress(json.dumps(result, separators=(",", ":")).encode(), mtime=0))
