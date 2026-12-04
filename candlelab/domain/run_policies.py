"""Pure execution-policy serialization shared by request orchestration."""

import json
from decimal import Decimal
from candlelab.domain.engine import ENGINE_VERSION, EXECUTION_POLICY
from candlelab.domain.numbers import NUMERIC_POLICY, wire


def strategy_policy(
    strategy_id, spec, parameters, instrument, *, has_auxiliary, execution=None, liquidate=False
):
    policy = {
        "engine_version": ENGINE_VERSION if spec.category == "legacy" else "CANDLELAB_ENGINE@2",
        "strategy_data_policy": "AUXILIARY_OPEN_SNAPSHOT@1" if has_auxiliary else "OHLCV@1",
        "execution_policy": EXECUTION_POLICY
        if spec.category == "legacy"
        else "TUTORIAL_NEXT_OPEN_LIMITS_COLLATERAL@1",
        "numeric_policy": NUMERIC_POLICY,
        "quantity_step": instrument.quantity_step,
        "instrument_version": instrument.version,
        "slippage": "0",
    }
    from candlelab.domain.report_strategies import SPECS as REPORT_STRATEGIES

    if strategy_id in REPORT_STRATEGIES:
        policy["engine_version"] = ENGINE_VERSION
        policy["execution_policy"] = EXECUTION_POLICY
    from candlelab.domain.report_stop_strategies import SPECS as STOP_STRATEGIES
    from candlelab.domain.stop_orders import (
        STOP_ENGINE_VERSION,
        STOP_EXECUTION_POLICY,
        STOP_ORDER_CONTRACT,
    )

    if strategy_id in STOP_STRATEGIES:
        policy["engine_version"] = STOP_ENGINE_VERSION
        policy["execution_policy"] = STOP_EXECUTION_POLICY
        policy["order_contract"] = STOP_ORDER_CONTRACT
    from candlelab.domain.report_final_strategies import (
        PROTECTED_IDS,
        SPECS as FINAL_STRATEGIES,
        RISK_ENGINE_VERSION,
        RISK_EXECUTION_POLICY,
        slippage_rate,
    )

    if strategy_id in FINAL_STRATEGIES:
        policy["engine_version"] = ENGINE_VERSION
        policy["execution_policy"] = EXECUTION_POLICY
    if strategy_id in PROTECTED_IDS:
        policy["engine_version"] = RISK_ENGINE_VERSION
        policy["execution_policy"] = RISK_EXECUTION_POLICY
        policy["order_contract"] = RISK_EXECUTION_POLICY
        policy["slippage"] = wire(slippage_rate(parameters))
        policy["end_policy"] = parameters.end_policy
        policy["min_notional"] = parameters.min_notional
    if strategy_id == "CUSTOM_COMBINATION@1":
        policy["engine_version"] = "CANDLELAB_COMPOSITION@1"
        policy["execution_policy"] = "SAME_CLOSE_VOTES_NEXT_OPEN@1"
    if execution is not None:
        from candlelab.domain.execution_profile import validate_profile_strategy

        validate_profile_strategy(spec)
        policy["engine_version"] = "CANDLELAB_UNIFORM_SPOT@1"
        if strategy_id == "TV_BAR_UP_DOWN@1":
            policy["engine_version"] = "CANDLELAB_UNIFORM_SPOT@2"
            policy["strategy_risk_policy"] = "DAILY_UTC_LOSS@1"
        policy["execution_policy"] = "UNIFORM_SPOT@1"
        policy["execution_profile"] = execution.model_dump_json(exclude_none=True)
        policy["slippage"] = wire(Decimal(execution.slippage_bps) / 10000)
        policy["end_policy"] = execution.end_policy
        policy["min_notional"] = execution.min_notional
    if liquidate and execution is None:
        policy["forced_end_policy"] = "liquidate"
        policy["execution_policy"] += "+FINAL_CLOSE_LIQUIDATION@1"
    return policy


def analysis_policy(request, instrument, source_snapshots):
    from candlelab.domain.analysis import ANALYSIS_ID

    return {
        "engine_version": "CANDLELAB_ANALYSIS@1",
        "execution_policy": "NO_ORDERS@1",
        "analysis_contract": ANALYSIS_ID,
        "numeric_policy": NUMERIC_POLICY,
        "quantity_step": instrument.quantity_step,
        "instrument_version": instrument.version,
        **(
            {"analysis_sources": json.dumps(source_snapshots, sort_keys=True)}
            if source_snapshots
            else {}
        ),
        "strategy_data_policy": "OHLCV_AND_EXPLICIT_EXTERNAL_SNAPSHOT@1"
        if any("snapshot_json" in s.parameters for s in request.indicators)
        else "OHLCV_AND_EXPLICIT_COMPARISON_CLOSE@1"
        if any(
            s.indicator_id in {"RETURN_CORRELATION@1", "CORRELATION@2"} for s in request.indicators
        )
        else "OHLCV_CLOSE@1",
        "slippage": "0",
    }
