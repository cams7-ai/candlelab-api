"""Configurable selections retain every historical mode and public contract."""

import json
from pathlib import Path
from decimal import localcontext

import pytest

from candlelab.domain.analysis import AnalysisRequest, analysis_metadata
from candlelab.domain.errors import AppError
from candlelab.domain.indicators.runtime import IndicatorGraph, indicator_catalog, resolve_indicator
from test_indicator_reuse import datasets, output_digest


NEW_IDS = {"EMA@3", "MACD@3", "DONCHIAN@3", "TECHNICAL_RATINGS@3", "ANCHORED_VWAP@3"}
MODES = [
    ("EMA@1", {}, "EMA@3", {"initialization": "sma_seed"}),
    ("EMA@2", {}, "EMA@3", {"initialization": "first_close"}),
    ("MACD@1", {}, "MACD@3", {"initialization": "sma_seed"}),
    ("MACD@2", {}, "MACD@3", {"initialization": "first_close"}),
    ("DONCHIAN@1", {}, "DONCHIAN@3", {"window": "previous_candles"}),
    ("DONCHIAN@2", {}, "DONCHIAN@3", {"window": "including_current"}),
    (
        "TECHNICAL_RATINGS_MA@1",
        {},
        "TECHNICAL_RATINGS@3",
        {"group": "mas", "ma_rules": "unshifted_cloud"},
    ),
    ("TECHNICAL_RATINGS@2", {}, "TECHNICAL_RATINGS@3", {}),
    ("TECHNICAL_RATINGS@2", {"group": "mas"}, "TECHNICAL_RATINGS@3", {"group": "mas"}),
    (
        "TECHNICAL_RATINGS@2",
        {"group": "oscillators"},
        "TECHNICAL_RATINGS@3",
        {"group": "oscillators"},
    ),
    ("ANCHORED_VWAP@1", {}, "ANCHORED_VWAP@3", {"anchor": "dataset"}),
    ("ANCHORED_VWAP@2", {}, "ANCHORED_VWAP@3", {}),
    ("VWAP@1", {}, "ANCHORED_VWAP@3", {"anchor": "day"}),
    ("VWAP_PERIODIC@1", {}, "ANCHORED_VWAP@3", {"anchor": "dataset_period", "period_days": 3}),
    (
        "VWAP_PERIODIC@1",
        {"days": 2},
        "ANCHORED_VWAP@3",
        {"anchor": "dataset_period", "period_days": 2},
    ),
]


@pytest.fixture(scope="module")
def data():
    return datasets()


@pytest.mark.parametrize("old_id,old_parameters,new_id,new_parameters", MODES)
def test_modes_match_historical_outputs(old_id, old_parameters, new_id, new_parameters, data):
    for candles in data.values():
        old = IndicatorGraph().prepare(old_id, old_parameters)
        new = IndicatorGraph().prepare(new_id, new_parameters)
        for candle in candles:
            expected, actual = old(candle), new(candle)
            assert {key: actual[key] for key in expected} == expected
            assert new(candle) == actual


def test_old_contracts_and_frozen_outputs_are_unchanged(data):
    reference = json.loads(
        (Path(__file__).parent / "fixtures/configurable_legacy_reference.json").read_text()
    )
    from candlelab.domain.indicators.aliases import ALIASES
    from candlelab.domain.indicators.runtime import indicator_definition

    assert [item for item in indicator_catalog() if item["id"] not in NEW_IDS] == [
        item for item in reference["catalog"] if item["id"] not in ALIASES
    ]
    for item in reference["catalog"]:
        if item["id"] in ALIASES:
            compatible = indicator_definition(item["id"])
            for field in ("parameters_schema", "defaults", "outputs"):
                assert compatible[field] == item[field]
    for case in reference["cases"]:
        for name, candles in data.items():
            assert output_digest(case["id"], case["parameters"], candles) == case["outputs"][name]


@pytest.mark.parametrize(
    "identifier,parameters",
    [
        ("EMA@3", {"initialization": "invalid"}),
        ("MACD@3", {"fast": 26, "slow": 12}),
        ("DONCHIAN@3", {"window": True}),
        ("TECHNICAL_RATINGS@3", {"ma_rules": "invalid"}),
        ("ANCHORED_VWAP@3", {"period_days": 0}),
    ],
)
def test_invalid_configuration_is_rejected(identifier, parameters):
    with pytest.raises(AppError):
        resolve_indicator(identifier, parameters)


def test_plot_metadata_for_configurable_ratings_and_vwap():
    request = AnalysisRequest.model_validate(
        {
            "indicators": [
                dict(key="ratings", indicator_id="TECHNICAL_RATINGS@3", parameters={}),
                dict(key="vwap", indicator_id="ANCHORED_VWAP@3", parameters={}),
                dict(key="macd", indicator_id="MACD@3", parameters={}),
            ]
        }
    )
    metadata = analysis_metadata(request)
    assert metadata["ratings__rating"]["unit"] == "rating"
    assert metadata["ratings__rating"]["bounds"] == [-1, 1]
    assert metadata["vwap__value"]["pane"] == "price"
    assert metadata["macd__histogram"]["style"] == "histogram"


def test_ema_seed_and_donchian_window_are_observable(data):
    first = data["boundaries"][0]
    assert IndicatorGraph().prepare("EMA@3", {})(first)["value"] == first.close
    assert IndicatorGraph().prepare("EMA@3", {"initialization": "sma_seed"})(first)["value"] is None
    current = IndicatorGraph().prepare("DONCHIAN@3", {"period": 1})(first)
    prior = IndicatorGraph().prepare("DONCHIAN@3", {"period": 1, "window": "previous_candles"})(
        first
    )
    assert current == dict(upper=first.high, lower=first.low)
    assert prior == dict(lower=None, upper=None)


def test_periodic_vwap_keeps_dataset_origin_with_explicit_start(data):
    candles = data["boundaries"]
    read = IndicatorGraph().prepare(
        "ANCHORED_VWAP@3",
        dict(
            anchor="dataset_period",
            period_days=2,
            source="close",
            anchor_time_ms=candles[1].open_time_ms,
        ),
    )
    values = [read(candle)["value"] for candle in candles]
    assert values[0] is None
    assert values[48] == candles[48].close


@pytest.mark.parametrize(
    "identifier,parameters",
    [
        ("EMA@3", {"initialization": "sma_seed", "period": 5}),
        ("MACD@3", {"initialization": "sma_seed", "fast": 3, "slow": 5, "signal": 2}),
        ("DONCHIAN@3", {"window": "previous_candles", "period": 5}),
        ("TECHNICAL_RATINGS@3", {"group": "mas", "ma_rules": "unshifted_cloud"}),
        ("ANCHORED_VWAP@3", {"anchor": "dataset_period", "period_days": 2}),
    ],
)
def test_http_worker_freezes_explicit_modes(client, store, rows, identifier, parameters):
    from conftest import upload, session
    from candlelab.worker import Worker

    dataset = upload(client, rows).json()
    sess = session(client, dataset["id"]).json()
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/analyses",
        json={
            "indicators": [dict(key="configured", indicator_id=identifier, parameters=parameters)],
        },
    )
    assert response.status_code == 202, response.text
    run = response.json()
    assert Worker(store).once()
    done = client.get("/api/v1/runs/" + run["id"]).json()
    assert done["status"] == "completed", done
    selection = json.loads(done["parameters"]["indicators_json"])["indicators"][0]
    assert selection["indicator_id"] == identifier
    assert all(selection["parameters"][key] == value for key, value in parameters.items())
    assert done["series_metadata"] == run["series_metadata"]


@pytest.mark.parametrize("precision", [9, 28, 50])
@pytest.mark.parametrize("old_id,old_parameters,new_id,new_parameters", MODES[:8])
def test_constructor_precision_matches_selected_mode(
    precision, old_id, old_parameters, new_id, new_parameters, data
):
    with localcontext() as context:
        context.prec = precision
        old = IndicatorGraph().prepare(old_id, old_parameters)
        new = IndicatorGraph().prepare(new_id, new_parameters)
        for candle in data["real"][:250]:
            expected, actual = old(candle), new(candle)
            assert {key: actual[key] for key in expected} == expected
