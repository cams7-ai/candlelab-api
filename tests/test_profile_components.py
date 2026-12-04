"""Independent profile annex, histogram boundaries and causal minute-source checks."""

import gzip
import json
import math
from dataclasses import replace
from decimal import Decimal as D, localcontext
from pathlib import Path
import pytest
from candlelab.domain.analysis import AnalysisRequest, analysis_metadata
from candlelab.domain.candles import parse_candles
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.profile_components import volume_profile
from candlelab.domain.indicators.runtime import IndicatorGraph, resolve_indicator

REFERENCE = json.loads(
    gzip.decompress(
        (Path(__file__).parent / "fixtures/report_profile_reference.json.gz").read_bytes()
    )
)
ID = "PRIOR_DAY_VOLUME_PROFILE@1"


def data():
    return parse_candles(REFERENCE["candles"], "1m", 2000)


def test_real_annex_levels_first_availability_and_stability():
    graph = IndicatorGraph()
    points = [graph.read(ID, {}, c) for c in data()]
    assert all(all(v is None for v in p.values()) for p in points[:1440])
    for field, expected in REFERENCE["expected"].items():
        assert math.isclose(float(points[1440][field]), expected, rel_tol=1e-9, abs_tol=1e-8)
    assert all(p == points[1440] for p in points[1440:])


def test_manual_ties_are_lowest_poc_and_left_first_value_area():
    rows = [(D(30), D(2)), (D(33), D(5)), (D(36), D(2))]
    assert volume_profile(rows, D(10), D(14), 4, D(".7")) == dict(
        poc=D("11.5"), val=D(10), vah=D(12)
    )
    assert volume_profile([(D(30), D(5)), (D(36), D(5))], D(10), D(14), 4, D(".5")) == dict(
        poc=D("10.5"), val=D(10), vah=D(11)
    )


def test_exact_bin_edges_include_high_in_last_bin_and_full_area_stops_at_volume():
    result = volume_profile([(D(33), D(1)), (D(42), D(4))], D(10), D(14), 4, D(1))
    assert result == dict(poc=D("13.5"), val=D(11), vah=D(14))


def test_flat_price_and_zero_volume_conventions():
    assert volume_profile([(D(30), D(7))], D(10), D(10), 24, D(".7")) == dict(
        poc=D(10), val=D(10), vah=D(10)
    )
    assert volume_profile([(D(30), D(0))], D(10), D(10), 24, D(".7")) == dict(
        poc=None, val=None, vah=None
    )
    graph = IndicatorGraph()
    for c in data():
        result = graph.read(ID, {}, replace(c, base_volume=D(0)))
    assert result["poc"] is None and result["val"] is None and result["vah"] is None
    assert result["previous_high"] is not None and result["profile_day_time_ms"] is not None


def test_partial_first_day_is_not_used_and_next_complete_day_recovers():
    rows = data()
    second = [
        replace(c, open_time_ms=c.open_time_ms + 86400000, close_time_ms=c.close_time_ms + 86400000)
        for c in rows
    ]
    graph = IndicatorGraph()
    for c in rows[1:1440] + second[:1440]:
        result = graph.read(ID, {}, c)
    assert result["poc"] is None
    result = graph.read(ID, {}, second[1440])
    assert result["profile_day_time_ms"] == rows[0].open_time_ms + 86400000
    assert result["poc"] is not None


def test_prefix_causality_environment_precision_and_isolation():
    rows = data()

    def calculate(items, precision):
        with localcontext() as ctx:
            ctx.prec = precision
            graph = IndicatorGraph()
            return [graph.read(ID, {}, c) for c in items]

    full = calculate(rows, 9)
    assert full == calculate(rows, 70)
    changed = rows[:1450] + [replace(c, high=c.high + 1000) for c in rows[1450:]]
    assert calculate(changed, 9)[:1450] == full[:1450]
    assert calculate(rows[:1440], 9) == full[:1440]
    assert calculate(rows[1440:], 9)[-1]["poc"] is None


@pytest.mark.parametrize(
    "params",
    [
        {"bins": 1},
        {"bins": 201},
        {"bins": True},
        {"bins": "24"},
        {"value_area_fraction": "0"},
        {"value_area_fraction": "1.01"},
        {"value_area_fraction": "NaN"},
        {"value_area_fraction": 0.7},
    ],
)
def test_invalid_parameters(params):
    with pytest.raises(AppError):
        resolve_indicator(ID, params)


def test_decimal_parameter_normalization_is_context_independent():
    with localcontext() as ctx:
        ctx.prec = 6
        _, p = resolve_indicator(ID, dict(value_area_fraction="0.7123456789012345678901234567890"))
    assert p.value_area_fraction == "0.712345678901234567890123456789"


def test_rejects_nonminute_or_discontinuous_input():
    c = data()[0]
    with pytest.raises(AppError):
        IndicatorGraph().read(ID, {}, replace(c, close_time_ms=c.open_time_ms + 299999))
    graph = IndicatorGraph()
    graph.read(ID, {}, c)
    with pytest.raises(AppError):
        graph.read(ID, {}, data()[2])


def test_metadata_separates_origin_and_preserves_selected_output():
    request = AnalysisRequest(
        indicators=[dict(key="perfil", indicator_id=ID, outputs=["poc", "profile_day_time_ms"])]
    )
    metadata = analysis_metadata(request)
    assert set(metadata) == {"perfil__poc", "perfil__profile_day_time_ms"}
    assert metadata["perfil__poc"]["unit"] == "price" and metadata["perfil__poc"]["pane"] == "price"
    assert metadata["perfil__profile_day_time_ms"]["unit"] == "timestamp_ms"


def test_http_rejects_wrong_dataset_before_queue_and_persists_minute_snapshot(client, store, rows):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    body = {"indicators": [dict(key="perfil", indicator_id=ID, outputs=["poc"])]}
    result = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=body)
    assert result.status_code == 422
    dataset = client.post(
        "/api/v1/datasets",
        data={"symbol": "BTCUSDT", "interval": "1m"},
        files={
            "file": ("minutes.json", json.dumps(REFERENCE["candles"]).encode(), "application/json")
        },
    ).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(f"/api/v1/sessions/{sess['id']}/analyses", json=body)
    assert response.status_code == 202, response.text
    run = response.json()
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed" and done["summary"] is None
    assert done["series_metadata"] == run["series_metadata"] and set(done["series_metadata"]) == {
        "perfil__poc"
    }
    assert done["dataset_snapshot"]["id"] == dataset["id"]
