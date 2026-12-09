"""Full event/ledger/equity references frozen before execution-kernel extraction."""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from candlelab.domain.engine import simulate
from candlelab.domain.execution_profile import ExecutionProfile, simulate_profile
from candlelab.domain.strategies import strategy_spec
from test_indicator_reuse import digest
from test_strategy_reuse import data_sets, FIXTURE as STRATEGY_FIXTURE
from test_tutorial import auxiliary

FIXTURE = Path(__file__).parent / "fixtures/execution_rule_reuse_reference.json"


def specifications():
    result = []
    for item in json.loads(STRATEGY_FIXTURE.read_text())["catalog"]:
        identifier = item["id"]
        parameters = {"warmup_bars": 0} if "warmup_bars" in item["defaults"] else {}
        for end in ("keep_open", "liquidate"):
            if identifier != "ORDER_COMBINATION@1":
                result.append(
                    dict(
                        strategy_id=identifier,
                        parameters=parameters,
                        dataset="synthetic",
                        mode="native",
                        end_policy=end,
                    )
                )
            if not item["required_data"]:
                result.append(
                    dict(
                        strategy_id=identifier,
                        parameters=parameters,
                        dataset="synthetic",
                        mode="uniform",
                        end_policy=end,
                    )
                )
    for identifier in (
        "TV_GREEDY@1",
        "TV_BAR_UP_DOWN@1",
        "TV_TECHNICAL_RATINGS@1",
        "TV_TECHNICAL_RATINGS@2",
    ):
        result.append(
            dict(
                strategy_id=identifier,
                parameters={"warmup_bars": 0},
                dataset="real",
                mode="native",
                end_policy="liquidate",
            )
        )
    return result


def trace(case, data):
    identifier = case["strategy_id"]
    parameters = dict(case["parameters"])
    if strategy_spec(identifier).required_data:
        parameters["auxiliary_json"] = json.dumps(auxiliary(data))
    if case["mode"] == "uniform":
        profile = ExecutionProfile(
            slippage_bps="7",
            allocation_pct="83",
            min_notional="0",
            stop_loss_pct="5",
            take_profit_pct="9",
            end_policy=case["end_policy"],
        )
        result = simulate_profile(
            data, identifier, parameters, D(1000), D(".001"), D(".000001"), profile
        )
    else:
        result = simulate(
            data,
            identifier,
            parameters,
            D(1000),
            D(".001"),
            D(".000001"),
            end_policy=case["end_policy"],
        )
    return digest(result)


@pytest.fixture(scope="module")
def execution_data():
    return data_sets()


@pytest.mark.parametrize(
    "case", json.loads(FIXTURE.read_text())["cases"]
)
def test_complete_execution_trace_is_unchanged(case, execution_data):
    assert trace(case["spec"], execution_data[case["spec"]["dataset"]]) == case["sha256"]
