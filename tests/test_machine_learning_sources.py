import copy
import hashlib
import json

import pytest

from candlelab.application.machine_learning_source import MachineLearningProvider
from candlelab.domain.errors import AppError
from conftest import upload
from test_pairs_trading_sources import klines


def predictions():
    return [
        {
            "open_time_ms": r[0],
            "probability": "0.700000000001",
            "trained_until_ms": r[0] - 1,
            "model_id": "test-model",
        }
        for r in klines(66)
    ]


def manifest(rows):
    return {
        "synthetic": True,
        "symbol": "BTCUSDT",
        "interval": "1h",
        "model_kind": "synthetic-not-trained",
        "replay": {
            "protocol": "ML_PREDICTIONS_REPLAY@1",
            "fixture": "MACHINE_LEARNING_12",
            "sha256": hashlib.sha256(
                json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "open_times_ms": [r["open_time_ms"] for r in rows],
        },
    }


def test_library_preserves_predictions(client):
    rows = predictions()
    response = client.post(
        "/api/v1/external-sources",
        json={
            "indicator_id": "MACHINE_LEARNING@1",
            "symbol": "BTCUSDT",
            "currency": "USDT",
            "name": "Predictions",
            "source": "test",
            "snapshot_json": json.dumps(rows),
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["first_observed_at_ms"] == rows[0]["open_time_ms"]
    assert json.loads(response.json()["snapshot_json"]) == rows


@pytest.mark.parametrize(
    "patch",
    [
        {"probability": "1.00001"},
        {"probability": "-0.1"},
        {"probability": 0.7},
        {"trained_until_ms": True},
        {"trained_until_ms": 1768176000000},
        {"model_id": " "},
        {"model_id": "x" * 201},
    ],
)
def test_invalid_library_predictions_do_not_publish(client, store, patch):
    rows = predictions()
    rows[0].update(patch)
    response = client.post(
        "/api/v1/external-sources",
        json={
            "indicator_id": "MACHINE_LEARNING@1",
            "symbol": "BTCUSDT",
            "name": "Bad",
            "source": "test",
            "snapshot_json": json.dumps(rows),
        },
    )
    assert response.status_code == 422, response.text
    assert store.db.external_sources.count_documents({}) == 0


def test_missing_mock_configuration(client):
    dataset = upload(client, klines(), interval="1h").json()
    response = client.post(
        "/api/v1/external-sources/machine-learning/mockoon", json={"dataset_id": dataset["id"]}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"


@pytest.mark.parametrize(
    "case",
    ["valid", "bad-model", "bad-hash", "bad-time", "bad-probability", "bad-cutoff", "missing"],
)
def test_prediction_contract(settings, store, case):
    provider = MachineLearningProvider(settings, store)
    rows = predictions()
    info = manifest(rows)
    replay = provider.manifest(info)
    if case == "bad-model":
        rows[0]["model_id"] = " "
    if case == "bad-hash":
        replay["sha256"] = "0" * 64
    if case == "bad-time":
        rows[0]["open_time_ms"] += 1
    if case == "bad-probability":
        rows[0]["probability"] = "2"
    if case == "bad-cutoff":
        rows[0]["trained_until_ms"] = rows[0]["open_time_ms"]
    if case == "missing":
        rows.pop()
    payload = {"synthetic": True, "symbol": "BTCUSDT", "interval": "1h", "observations": rows}
    if case == "valid":
        assert provider.predictions(payload, replay) == rows
    else:
        with pytest.raises(AppError) as error:
            provider.predictions(payload, replay)
        assert error.value.status == 502


@pytest.mark.parametrize(
    "patch",
    [
        {"synthetic": False},
        {"symbol": "ETHUSDT"},
        {"model_kind": "trained"},
        {"replay": {}},
        {"interval": "5m"},
    ],
)
def test_invalid_manifest(settings, store, patch):
    info = copy.deepcopy(manifest(predictions()))
    info.update(patch)
    with pytest.raises(AppError):
        MachineLearningProvider(settings, store).manifest(info)
