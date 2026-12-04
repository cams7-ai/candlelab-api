"""Explicit paired snapshots, causal Pearson returns and production job contract."""

import gzip
import json
from dataclasses import replace
from decimal import Decimal as D, localcontext
from pathlib import Path
from unittest.mock import patch
import pytest
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata, simulate_analysis
from candlelab.domain.candles import parse_candles
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.runtime import IndicatorGraph, resolve_indicator
from candlelab.domain.indicators.comparison_components import (
    CorrelationParameters,
    validate_comparison_coverage,
)
from candlelab.worker import Worker
from conftest import upload, session
from test_tutorial import candles

ID = "RETURN_CORRELATION@1"


def parameters(data, comparison=None, **extra):
    return dict(
        comparison_json=json.dumps(
            [
                dict(
                    open_time_ms=c.open_time_ms,
                    close_time_ms=c.close_time_ms,
                    close=str(comparison[i] if comparison else c.close),
                )
                for i, c in enumerate(data)
            ]
        ),
        **extra,
    )


def request(p):
    return {"indicators": [dict(key="corr", indicator_id=ID, parameters=p)]}


def values(data, p):
    return [r["values"]["corr__value"] for r in simulate_analysis(data, request(p))["indicators"]]


def test_annex_all_1200_values_and_causal_prefix():
    ref = json.loads(
        gzip.decompress(
            (Path(__file__).parent / "fixtures/report_correlation_reference.json.gz").read_bytes()
        )
    )
    data = parse_candles(ref["candles"], "1h", 2000)
    p = dict(comparison_json=json.dumps(ref["comparison"]))
    actual = values(data, p)
    for got, expected in zip(actual, ref["expected"], strict=True):
        if expected is None:
            assert got is None
        else:
            assert abs(float(got) - expected) < 1e-10
    assert values(data[:71], p) == actual[:71]
    assert actual[-1] is not None
    assert len([v for v in actual if v is not None]) == 1200


@pytest.mark.parametrize("sign", [1, -1])
def test_perfect_signed_returns_and_lag(sign):
    returns = [D(".01"), D("-.02"), D(".03"), D("-.01"), D(".02")]
    a, b = [D(100)], [D(200)]
    for r in returns:
        a.append(a[-1] * (1 + r))
        b.append(b[-1] * (1 + r * sign))
    data = candles(a)
    actual = values(data, parameters(data, b, period=3))
    assert actual[:3] == [None] * 3
    assert all(abs(D(v) - sign) < D("1e-40") for v in actual[3:])
    lagged = values(data, parameters(data, period=2, returns_lag=2))
    assert lagged[:3] == [None] * 3 and all(D(v) == 1 for v in lagged[3:])


def test_zero_variance_is_null_and_short_warmup_has_diagnostic():
    data = candles([100] * 10)
    p = parameters(data, period=3)
    result = simulate_analysis(data, request(p))
    assert all(v is None for v in values(data, p))
    assert result["diagnostics"] == ["NO_VALID_VALUES:corr"]
    assert result["summary"] is None
    assert all(result[k] == [] for k in ["events", "equity", "ledger", "evaluations"])
    varying = candles(range(100, 110))
    assert values(varying, parameters(varying, [200] * 10, period=3)) == [None] * 10


@pytest.mark.parametrize(
    "patch_row",
    [
        dict(close="0"),
        dict(close="-1"),
        dict(close="1e3"),
        dict(close=10),
        dict(close="NaN"),
        dict(close="1000000000001"),
        dict(close="0.0000000000001"),
        dict(open_time_ms=True),
        dict(close_time_ms=0),
        dict(extra=1),
    ],
)
def test_invalid_snapshot_rows(patch_row):
    row = dict(open_time_ms=60000, close_time_ms=119999, close="100") | patch_row
    with pytest.raises(AppError):
        resolve_indicator(ID, dict(comparison_json=json.dumps([row])))


@pytest.mark.parametrize(
    "raw",
    [
        "null",
        "{}",
        "invalid",
        '[{"open_time_ms":1,"close_time_ms":2,"close":"1"},{"open_time_ms":1,"close_time_ms":2,"close":"1"}]',
    ],
)
def test_invalid_json_order_and_duplicates(raw):
    with pytest.raises(AppError):
        resolve_indicator(ID, dict(comparison_json=raw))


@pytest.mark.parametrize(
    "p",
    [
        dict(period=True),
        dict(period=1),
        dict(returns_lag=0),
        dict(returns_lag="2"),
        dict(comparison_symbol="eth/usdt"),
    ],
)
def test_invalid_settings(p):
    with pytest.raises(AppError):
        resolve_indicator(ID, p)


def test_context_canonical_snapshot_and_prepared_graph_reuse():
    data = candles([100, 101, 99, 103, 102])
    p = parameters(data, period=2)
    before = json.dumps(p)
    graph = IndicatorGraph()
    with patch(
        "candlelab.domain.indicators.runtime.resolve_indicator", wraps=resolve_indicator
    ) as resolve:
        read = graph.prepare(ID, p)
        with localcontext() as ctx:
            ctx.prec = 8
            actual = [read(c)["value"] for c in data]
        assert resolve.call_count == 1
    expected = values(data, p)
    assert [None if v is None else D(expected[i]) for i, v in enumerate(actual)] == actual
    assert json.dumps(p) == before
    assert graph.update_count == len(data)
    assert read(data[-1]) == {"value": actual[-1]}
    with pytest.raises(AppError):
        read(data[0])
    with pytest.raises(AppError):
        read(replace(data[-1], close=D(7)))
    p["period"] = 5
    assert read(data[-1]) == {"value": actual[-1]}
    metadata = analysis_metadata(AnalysisRequest.model_validate(request(parameters(data))))
    assert metadata["corr__value"]["bounds"] == [-1, 1]
    assert metadata["corr__value"]["unit"] == "correlation"


def test_missing_or_misaligned_reference_is_never_filled():
    data = candles([100, 101, 103])
    p = parameters(data)
    for rows in [[], json.loads(p["comparison_json"])[1:]]:
        with pytest.raises(AppError):
            values(data, dict(comparison_json=json.dumps(rows)))
    wrong = json.loads(p["comparison_json"])
    wrong[0]["close_time_ms"] += 1
    with pytest.raises(AppError):
        values(data, dict(comparison_json=json.dumps(wrong)))
    with pytest.raises(AppError):
        validate_comparison_coverage(CorrelationParameters(**parameters(data)), [data[0], data[2]])


def test_http_coverage_rejected_before_queue_and_worker_snapshot_idempotency(client, store, rows):
    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    path = f"/api/v1/sessions/{sess['id']}/analyses"
    data = list(store.candles(dataset["id"]))
    p = parameters(data, period=2)
    ref = json.loads(p["comparison_json"])
    for bad in [
        [],
        ref[1:],
        ref
        + [
            {
                **ref[-1],
                "open_time_ms": ref[-1]["open_time_ms"] + 300000,
                "close_time_ms": ref[-1]["close_time_ms"] + 300000,
            }
        ],
        [{**r, "close_time_ms": r["close_time_ms"] + 1} for r in ref],
    ]:
        response = client.post(path, json=request(dict(comparison_json=json.dumps(bad))))
        assert response.status_code == 422, response.text
        assert store.db.runs.count_documents({}) == 0
    body = request(p)
    response = client.post(path, json=body, headers={"Idempotency-Key": "paired"})
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["policy"]["strategy_data_policy"] == "OHLCV_AND_EXPLICIT_COMPARISON_CLOSE@1"
    # Whitespace and JSON property order do not change the canonical snapshot.
    body["indicators"][0]["parameters"]["comparison_json"] = json.dumps(
        [{k: r[k] for k in reversed(r)} for r in ref], indent=2
    )
    assert (
        client.post(path, json=body, headers={"Idempotency-Key": "paired"}).json()["id"]
        == run["id"]
    )
    assert Worker(store).once()
    final = client.get("/api/v1/runs/" + run["id"]).json()
    assert final["status"] == "completed" and final["summary"] is None
    assert final["parameters"] == run["parameters"]
    points = client.get(f"/api/v1/runs/{run['id']}/series?kind=indicators&limit=1000").json()[
        "items"
    ]
    assert [r["values"]["corr__value"] for r in points] == values(data, p)
    assert client.get(f"/api/v1/runs/{run['id']}/series?kind=events").json()["items"] == []


def test_combined_snapshot_size_is_bounded_before_persistence():
    # Each valid snapshot fits its field limit, but four combined cannot fit a run.
    snapshot = json.dumps(
        [
            dict(
                open_time_ms=i * 60000,
                close_time_ms=(i + 1) * 60000 - 1,
                close="123456.123456789012",
            )
            for i in range(30000)
        ]
    )
    with pytest.raises(ValueError, match="8 MiB"):
        AnalysisRequest(
            indicators=[
                dict(key=f"c{i}", indicator_id=ID, parameters=dict(comparison_json=snapshot))
                for i in range(4)
            ]
        )
