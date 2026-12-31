"""Single versioned representation of a persisted secondary processing source."""

from dataclasses import dataclass
from typing import Any, Mapping

from pydantic import ValidationError

from candlelab.domain.errors import invalid
from candlelab.domain.secondary_signals import (
    CONTRACT,
    FAST_CONTRACT,
    MODERN_CONTRACTS,
    contract_for,
    LEGACY_CONTRACT,
    PREVIOUS_CONTRACT,
    HISTORICAL_PRIMARY_CONTRACT,
    SecondarySignals,
)

EXECUTION_CONTRACT = "PRIMARY_NEXT_OPEN@1"
FAST_EXECUTION_CONTRACT = "SECONDARY_NEXT_OPEN@1"


@dataclass(frozen=True)
class SecondarySnapshot:
    config: SecondarySignals
    content_hash: str
    contract: str = CONTRACT

    @classmethod
    def capture(cls, source: Mapping[str, Any], config: SecondarySignals) -> "SecondarySnapshot":
        snapshot = cls(
            config=config, content_hash=source["content_hash"], contract=contract_for(config)
        )
        snapshot.validate_source(source)
        return snapshot

    @classmethod
    def from_policy(cls, policy: Mapping[str, Any]) -> "SecondarySnapshot":
        try:
            config = SecondarySignals.model_validate_json(policy["secondary_signals"])
            if (
                policy["secondary_contract"]
                not in (
                    CONTRACT,
                    FAST_CONTRACT,
                    HISTORICAL_PRIMARY_CONTRACT,
                    PREVIOUS_CONTRACT,
                    LEGACY_CONTRACT,
                )
                or policy["secondary_dataset_id"] != config.dataset_id
                or policy["secondary_interval"] != config.interval
                or not isinstance(policy["secondary_content_hash"], str)
                or not policy["secondary_content_hash"]
                or (policy["secondary_contract"] == FAST_CONTRACT) != config.execute_on_secondary
                or (
                    policy["secondary_contract"] == FAST_CONTRACT
                    and (
                        policy.get("secondary_execution_interval") != config.interval
                        or policy.get("secondary_execution_contract") != FAST_EXECUTION_CONTRACT
                        or policy.get("secondary_end_policy") != "LIQUIDATE_FINAL_SECONDARY_OPEN@1"
                    )
                )
            ):
                raise ValueError("Inconsistent secondary snapshot")
            return cls(
                config=config,
                content_hash=policy["secondary_content_hash"],
                contract=policy["secondary_contract"],
            )
        except (KeyError, TypeError, ValueError, ValidationError):
            raise invalid(
                "secondary_signals", "Snapshot secundário inválido ou incompatível."
            ) from None

    def policy_fields(self) -> dict[str, str]:
        if (self.contract == FAST_CONTRACT) != self.config.execute_on_secondary:
            raise invalid(
                "secondary_signals", "O relógio de execução diverge do contrato secundário."
            )
        semantics = (
            {
                "secondary_cooldown_policy": "EXECUTED_BUY_MIN_INTERVAL@1",
                "secondary_pivot_policy": "FILL_WHILE_OPEN_TOUCH_WHILE_FLAT@1",
                "secondary_equity_interval": self.config.interval,
                "secondary_detailed_equity": "equity_secondary",
                "secondary_volume_validation": "BASE_VOLUME_ABS_1E_8@1",
            }
            if self.contract in MODERN_CONTRACTS
            else {}
        )
        return {
            **semantics,
            **(
                {
                    "secondary_execution_interval": self.config.interval,
                    "secondary_execution_contract": FAST_EXECUTION_CONTRACT,
                    "secondary_end_policy": "LIQUIDATE_FINAL_SECONDARY_OPEN@1",
                }
                if self.contract == FAST_CONTRACT
                else {}
            ),
            "secondary_contract": self.contract,
            "secondary_signals": self.config.model_dump_json(),
            "secondary_dataset_id": self.config.dataset_id,
            "secondary_content_hash": self.content_hash,
            "secondary_interval": self.config.interval,
        }

    @property
    def execution_contract(self) -> str:
        return FAST_EXECUTION_CONTRACT if self.contract == FAST_CONTRACT else EXECUTION_CONTRACT

    def validate_source(self, source: Mapping[str, Any]) -> None:
        if (
            source["id"] != self.config.dataset_id
            or source["content_hash"] != self.content_hash
            or source["interval"] != self.config.interval
        ):
            raise invalid(
                "secondary_signals",
                "A fonte secundária diverge do snapshot deste processamento.",
            )
