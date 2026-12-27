from dataclasses import replace
from decimal import Decimal as D
import pytest
from conftest import upload, session
from candlelab.domain.candles import Candle, INTERVALS
from candlelab.domain.strategy_types import Evaluation
from candlelab.domain.secondary_signals import (
    SecondarySignals,
    SecondarySignalFilter,
    simulate_secondary,
)
from candlelab.worker import Worker


def series(interval="5m"):
    # Fully consistent OHLC; minute closes increase, including each hour's final close.
    start = 1767225600000
    lower = []
    duration = INTERVALS[interval]
    ratio = 3_600_000 // duration
    for i in range(8 * ratio):
        price = D(100 + i)
        lower.append(
            Candle(
                start + i * duration,
                price,
                price + 2,
                price - 1,
                price + D("0.9"),
                D(1),
                start + (i + 1) * duration - 1,
                D(100),
                1,
                D(0),
                D(0),
                "0",
            )
        )
    main = [
        replace(
            lower[i],
            high=max(c.high for c in lower[i : i + ratio]),
            low=min(c.low for c in lower[i : i + ratio]),
            close=lower[i + ratio - 1].close,
            close_time_ms=lower[i + ratio - 1].close_time_ms,
            base_volume=D(ratio),
        )
        for i in range(0, len(lower), ratio)
    ]
    return main, lower


def rows(candles):
    return [
        [
            c.open_time_ms,
            str(c.open),
            str(c.high),
            str(c.low),
            str(c.close),
            str(c.base_volume),
            c.close_time_ms,
            str(c.quote_volume),
            c.trade_count,
            str(c.taker_base_volume),
            str(c.taker_quote_volume),
            c.reserved,
        ]
        for c in candles
    ]


class AlwaysBuy:
    def on_close(self, candle):
        return Evaluation({}, True, "BUY", "TEST")


def config(**extra):
    return SecondarySignals(
        dataset_id="source",
        interval="5m",
        context_period=2,
        confirmations=2,
        cooldown_bars=3,
        **extra,
    )


def test_no_future_primary_candle_and_prefix_invariance():
    main, lower = series()

    def evaluate(primary, candles):
        strategy = SecondarySignalFilter(AlwaysBuy(), primary, config())
        return [strategy.on_close(c).side for c in candles]

    short = evaluate(main[:4], lower[:48])
    assert evaluate(main, lower)[:48] == short
    assert all(side is None for side in short[:23])
    assert short[23] == "BUY"  # the second hour is now closed, never earlier
    changed_future = main[:4] + [replace(c, close=D(0)) for c in main[4:]]
    assert evaluate(changed_future, lower)[:48] == short


def test_entry_filters_and_exits_and_duplicate_position():
    main, lower = series()
    strategy = SecondarySignalFilter(AlwaysBuy(), main, config())
    for candle in lower[:24]:
        evaluation = strategy.on_close(candle)
    assert evaluation.side == "BUY"
    assert strategy.on_close(lower[24]).reason == "SECONDARY_COOLDOWN"
    strategy.on_fill("BUY", lower[24].open)
    assert strategy.on_close(lower[25]).reason == "SECONDARY_NO_POSITION_CHANGE"

    class Exit:
        def on_close(self, c):
            return Evaluation({}, True, "SELL", "EXIT")

    strategy.strategy = Exit()
    assert strategy.on_close(replace(lower[26], close=lower[26].open)).side == "SELL"
    strategy.on_fill("SELL", lower[27].open)
    assert strategy.on_close(lower[27]).side is None


def test_small_body_and_confirmation_filter():
    main, lower = series()
    strategy = SecondarySignalFilter(AlwaysBuy(), main, config())
    for candle in lower[:23]:
        strategy.on_close(candle)
    candle = replace(lower[23], high=D(1000), low=D(0))
    assert strategy.on_close(candle).reason == "SECONDARY_SMALL_BODY"
    assert (
        strategy.on_close(replace(lower[24], close=lower[24].open)).reason
        == "SECONDARY_CONFIRMATION"
    )


def setup_run(client, interval="5m"):
    main, lower = series(interval)
    primary = upload(client, rows(main), "1h").json()
    source = upload(client, rows(lower), interval).json()
    root = f"/api/v1/datasets/{primary['id']}/visual-sources"
    assert client.post(root, json={"dataset_id": source["id"], "reused": False}).status_code == 200
    sess = session(client, primary["id"], visual_dataset_id=source["id"]).json()
    body = {
        "strategy_id": "SMA_CROSS@1",
        "parameters": {"short_window": 2, "long_window": 3},
        "secondary_signals": {
            "dataset_id": source["id"],
            "interval": interval,
            "context_period": 2,
            "confirmations": 1,
            "cooldown_bars": 0,
            "min_body_ratio": "0",
        },
    }
    return primary, source, sess, body


@pytest.mark.parametrize("interval", ["3m", "5m", "30m"])
def test_binding_worker_and_source_deletion_guard(client, store, interval):
    primary, source, sess, body = setup_run(client, interval)
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/runs", json=body, headers={"Idempotency-Key": "mtf"}
    )
    assert response.status_code == 202, response.text
    run = response.json()
    assert run["policy"]["secondary_interval"] == interval
    assert run["policy"]["secondary_dataset_id"] == source["id"]
    assert run["policy"]["secondary_content_hash"] == source["content_hash"]
    assert Worker(store).once()
    completed = client.get(f"/api/v1/runs/{run['id']}").json()
    assert completed["status"] == "completed", completed.get("error")
    assert client.delete(f"/api/v1/datasets/{source['id']}").status_code == 409
    assert (
        client.delete(f"/api/v1/datasets/{primary['id']}/visual-sources/{source['id']}").status_code
        == 409
    )


def test_strict_prices_interval_and_unlinked_source(client, store):
    primary, source, sess, body = setup_run(client)
    url = f"/api/v1/sessions/{sess['id']}/runs"
    body["secondary_signals"]["interval"] = "1m"
    assert client.post(url, json=body).status_code == 422
    body["secondary_signals"]["interval"] = "5m"
    store.db.candles.update_one({"dataset_id": source["id"]}, {"$set": {"close": "999"}})
    assert client.post(url, json=body).status_code == 422
    store.db.visual_sources.delete_many({})
    assert client.post(url, json=body).status_code == 422


def test_primary_only_policy_and_result_remain_unchanged(client, store):
    primary, source, sess, body = setup_run(client)
    del body["secondary_signals"]
    url = f"/api/v1/sessions/{sess['id']}/runs"
    run = client.post(url, json=body).json()
    assert "secondary_contract" not in run["policy"]
    assert "secondary_dataset_id" not in run["policy"]
    assert Worker(store).once()
    result = client.get(f"/api/v1/runs/{run['id']}").json()
    assert result["status"] == "completed"
    points = client.get(f"/api/v1/runs/{run['id']}/series", params={"kind": "indicators"}).json()[
        "items"
    ]
    assert len(points) == primary["candle_count"]


def test_run_fills_after_signals_on_lower_clock_and_keeps_primary_anchors(monkeypatch):
    from candlelab.domain.engine import simulate
    from types import SimpleNamespace
    from candlelab.domain.strategy_types import Parameters

    main, lower = series()
    monkeypatch.setattr(
        "candlelab.domain.engine.resolve",
        lambda *a: (
            SimpleNamespace(factory=lambda p: AlwaysBuy(), category="legacy"),
            Parameters(),
        ),
    )
    result = simulate_secondary(
        main,
        "TEST",
        {},
        D(1000),
        D("0.001"),
        D("0.000001"),
        secondary_candles=lower,
        secondary_config=config().model_dump(),
        base_runner=simulate,
        secondary_contract="SECONDARY_SIGNALS@1",
    )
    signals = {e["id"]: e for e in result["events"] if e["kind"] == "signal"}
    fills = [e for e in result["events"] if e["kind"] == "fill"]
    assert fills
    for fill in fills:
        signal = signals[fill["signal_id"]]
        assert signal["occurred_at_ms"] < fill["occurred_at_ms"]
        assert fill["occurred_at_ms"] - signal["occurred_at_ms"] == 1
        assert fill["open_time_ms"] in {c.open_time_ms for c in main}
    assert len(result["indicators"]) == len(main)
    assert D(result["summary"]["total_fees"]) > 0


def test_idempotency_includes_the_secondary_filters(client):
    primary, source, sess, body = setup_run(client)
    url = f"/api/v1/sessions/{sess['id']}/runs"
    headers = {"Idempotency-Key": "secondary-idempotent"}
    first = client.post(url, json=body, headers=headers)
    same = client.post(url, json=body, headers=headers)
    assert first.status_code == same.status_code == 202
    assert first.json()["id"] == same.json()["id"]
    body["secondary_signals"]["confirmations"] = 2
    assert client.post(url, json=body, headers=headers).status_code == 409


def test_worker_rejects_changed_source_snapshot(client, store):
    primary, source, sess, body = setup_run(client)
    run = client.post(f"/api/v1/sessions/{sess['id']}/runs", json=body).json()
    store.db.datasets.update_one({"id": source["id"]}, {"$set": {"content_hash": "changed"}})
    assert Worker(store).once()
    result = client.get(f"/api/v1/runs/{run['id']}").json()
    assert result["status"] == "failed"


def test_quarterly_preserves_the_secondary_clock(client, store):
    primary, source, sess, body = setup_run(client)
    response = client.post(
        f"/api/v1/sessions/{sess['id']}/quarterly-runs",
        json=body,
        headers={"Idempotency-Key": "secondary-quarter"},
    )
    assert response.status_code == 202, response.text
    items = response.json()["items"]
    assert items
    for item in items:
        assert item["run"]["policy"]["secondary_dataset_id"] == source["id"]
        assert item["run"]["policy"]["secondary_interval"] == "5m"
    assert Worker(store).once()
    completed = client.get(f"/api/v1/runs/{items[0]['run']['id']}").json()
    assert completed["status"] == "completed", completed.get("error")


def test_secondary_mode_rejects_a_second_execution_clock(client):
    primary, source, sess, body = setup_run(client)
    body["execution"] = {"intrabar_dataset_id": source["id"]}
    assert client.post(f"/api/v1/sessions/{sess['id']}/runs", json=body).status_code == 422


@pytest.mark.parametrize("common_profile", [False, True])
def test_bar_up_down_keeps_native_or_common_risk_on_the_secondary_clock(
    client, store, common_profile
):
    primary, source, sess, body = setup_run(client)
    body["strategy_id"] = "TV_BAR_UP_DOWN@1"
    body["parameters"] = {"warmup_bars": 2}
    if common_profile:
        body["execution"] = {}
    response = client.post(f"/api/v1/sessions/{sess['id']}/runs", json=body)
    assert response.status_code == 202, response.text
    run = response.json()
    assert Worker(store).once()
    completed = client.get(f"/api/v1/runs/{run['id']}").json()
    assert completed["status"] == "completed", completed.get("error")
    assert completed["summary"]["buy_fills"] >= 1
