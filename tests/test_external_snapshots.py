import gzip
import json
from pathlib import Path
import pytest
from candlelab.domain.analysis import simulate_analysis, AnalysisRequest
from candlelab.domain.candles import parse_candles
from candlelab.domain.indicators.runtime import resolve_indicator
from candlelab.domain.errors import AppError
from conftest import upload, session
from test_tutorial import candles


def simulate(data, indicator_id, parameters):
    return simulate_analysis(
        data, dict(indicators=[dict(key="study", indicator_id=indicator_id, parameters=parameters)])
    )


@pytest.fixture(scope="module")
def external():
    return json.loads(
        gzip.decompress(
            (Path(__file__).parent / "fixtures/report_external_reference.json.gz").read_bytes()
        )
    )


@pytest.mark.parametrize(
    "indicator_id,annex_id",
    [("BREADTH_LINE@1", "3"), ("BREADTH_RATIO@1", "4"), ("BREADTH_CVI@1", "35")],
)
def test_breadth_matches_full_real_universe(external, indicator_id, annex_id):
    data = parse_candles(external["candles"], "1h", 5000)
    p = dict(
        universe_json=json.dumps(external["universe"]),
        snapshot_json=json.dumps(external["breadth"]),
    )
    points = simulate(data, indicator_id, p)["indicators"]
    expected = next(iter(external["annex"][annex_id]["series"].values()))
    for row, value in zip(points, expected, strict=True):
        actual = row["values"]["study__value"]
        if value is None:
            assert actual is None
        else:
            assert float(actual) == pytest.approx(value, rel=1e-9, abs=1e-6)
    assert simulate(data[:50], indicator_id, p)["indicators"] == points[:50]


def test_lunar_true_utc_ephemerides_matches_report(external):
    data = parse_candles(external["candles"][-240:], "1h", 5000)
    points = simulate(data, "MOON_PHASES@1", {})["indicators"]
    for i, row in enumerate(points):
        assert float(row["values"]["study__illuminated_pct"]) == pytest.approx(
            external["lunar"]["illuminated_fraction"][-240 + i] * 100, abs=1e-10
        )
        assert float(row["values"]["study__angle"]) == pytest.approx(
            external["lunar"]["phase_angle_degrees"][-240 + i], abs=1e-10
        )


def test_futures_oi_matches_annex_without_forward_fill(external):
    data = parse_candles(external["candles"], "1h", 5000)
    p = dict(snapshot_json=json.dumps(external["oi"]))
    points = simulate(data, "OPEN_INTEREST@1", p)["indicators"]
    expected = next(iter(external["annex"]["74"]["series"].values()))
    for row, value in zip(points, expected, strict=True):
        actual = row["values"]["study__quantity"]
        if value is None:
            assert actual is None
        else:
            assert float(actual) == pytest.approx(value, rel=1e-12)
    assert any(r["values"]["study__quantity"] is None for r in points)


def test_targets_as_of_publication_expiry_and_explicit_absence():
    data = candles([100] * 6)
    row = dict(
        published_at_ms=data[2].open_time_ms,
        horizon_end_ms=data[4].close_time_ms,
        symbol="BTCUSDT",
        low="110",
        mean="120",
        high="130",
        analyst_count=5,
        provider="Test consensus",
        source_url="https://example.org/consensus",
    )
    p = dict(snapshot_json=json.dumps([row]))
    points = simulate(data, "ANALYST_PRICE_TARGET@1", p)["indicators"]
    assert [r["values"]["study__mean"] for r in points] == [None, None, "120", "120", "120", None]
    empty = simulate(data, "ANALYST_PRICE_TARGET@1", {})
    assert empty["diagnostics"] == ["NO_VALID_VALUES:study"]
    assert all(r["values"]["study__mean"] is None for r in empty["indicators"])
    for patch in [
        dict(low="140"),
        dict(analyst_count=0),
        dict(source_url="invented"),
        dict(horizon_end_ms=0),
    ]:
        with pytest.raises(AppError):
            resolve_indicator(
                "ANALYST_PRICE_TARGET@1", dict(snapshot_json=json.dumps([row | patch]))
            )


def test_external_http_rejects_incomplete_universe_before_queue(client, store, rows):
    ds = upload(client, rows).json()
    ss = session(client, ds["id"]).json()
    data = list(store.candles(ds["id"]))
    p = dict(
        universe_json='["BTCUSDT","ETHUSDT"]',
        snapshot_json=json.dumps(
            [
                dict(
                    open_time_ms=c.open_time_ms,
                    close_time_ms=c.close_time_ms,
                    assets={
                        s: dict(close=str(c.close), quote_volume="10")
                        for s in ["BTCUSDT", "ETHUSDT"]
                    },
                )
                for c in data[:-1]
            ]
        ),
    )
    response = client.post(
        f"/api/v1/sessions/{ss['id']}/analyses",
        json=dict(indicators=[dict(key="breadth", indicator_id="BREADTH_LINE@1", parameters=p)]),
    )
    assert response.status_code == 422, response.text
    assert store.db.runs.count_documents({}) == 0


def test_snapshots_total_limit_includes_external():
    selection = AnalysisRequest(
        indicators=[dict(key="a", indicator_id="ANALYST_PRICE_TARGET@1", parameters={})]
    )
    assert selection.indicators[0].parameters["snapshot_json"] == "[]"
    with pytest.raises(AppError):
        resolve_indicator(
            "OPEN_INTEREST@1",
            dict(snapshot_json='[{"observed_at_ms":false,"quantity":"10","value_usdt":"100"}]'),
        )


def test_lunar_phase_events_align_with_annex_instants(external):
    data = parse_candles(external["candles"][-1200:], "1h", 5000)
    points = simulate(data, "MOON_PHASES@1", {})["indicators"]
    actual = [
        (row["open_time_ms"], int(row["values"]["study__quarter"]))
        for row in points
        if row["values"]["study__quarter"] is not None
    ]
    expected = []
    for event in external["lunar"]["events"]:
        if data[0].open_time_ms <= event["time_ms"] <= data[-1].close_time_ms:
            expected.append((event["time_ms"] // 3600000 * 3600000, event["quarter"]))
    assert actual == expected
